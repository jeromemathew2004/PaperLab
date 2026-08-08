"""Stand-ins shared by the agent tests.

Each fake subclasses the interface it replaces, so mypy verifies it still
matches the real signature -- a stub that drifts from its interface makes tests
pass while production breaks.

The provider is scripted rather than mocked: an agent's behaviour depends on
*what the model said*, and a queue of pre-built responses says that plainly and
fails loudly when a test's expectations and the agent's call count disagree.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TypeVar, cast

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.agents.retrieval import RetrievalAgent
from core.agents.state import Finding
from core.chunking.chunk import Chunk, make_chunk_id
from core.db import models
from core.db.repositories import (
    ChunkRepository,
    ExperimentRepository,
    IndexVersionRepository,
    PaperRepository,
)
from core.db.unit_of_work import UnitOfWork
from core.llm.base import LLMProvider
from core.parser.document import Document, SectionKind
from core.reranking.base import Reranker
from core.retrieval.base import Retriever
from core.retrieval.vector_store.base import SearchResult

CHECKSUM = "a" * 64
OTHER_CHECKSUM = "b" * 64

SchemaT = TypeVar("SchemaT", bound=BaseModel)
_NO_SESSION = cast(Session, None)


def passages(*texts: str, checksum: str = CHECKSUM) -> tuple[SearchResult, ...]:
    """Build search results whose text is what the test wants the model to see."""
    return tuple(
        SearchResult(
            chunk=Chunk(
                id=make_chunk_id(checksum, index),
                document_checksum=checksum,
                index=index,
                text=text,
                page_number=index + 1,
                section=SectionKind.METHODOLOGY,
                section_title="Methods",
            ),
            score=1.0 - index / 100,
        )
        for index, text in enumerate(texts)
    )


@dataclass(frozen=True, slots=True)
class RetrievalCall:
    """One recorded call to :meth:`StubRetriever.retrieve`."""

    query: str
    k: int
    document_checksums: tuple[str, ...] | None
    sections: tuple[SectionKind, ...] | None


class StubRetriever(Retriever):
    """Returns a fixed ranking, or a different one per query.

    ``by_query`` is what makes a rewrite observable: the agent only improves if
    the second query returns something the first did not.
    """

    def __init__(
        self,
        results: Sequence[SearchResult] = (),
        *,
        by_query: dict[str, Sequence[SearchResult]] | None = None,
    ) -> None:
        self._default = tuple(results)
        self._by_query = {query: tuple(found) for query, found in (by_query or {}).items()}
        self.calls: list[RetrievalCall] = []

    def retrieve(
        self,
        query: str,
        k: int = 10,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        self.calls.append(
            RetrievalCall(
                query=query,
                k=k,
                document_checksums=tuple(document_checksums) if document_checksums else None,
                sections=tuple(sections) if sections else None,
            )
        )
        return self._by_query.get(query, self._default)[:k]


class RecordingReranker(Reranker):
    """Reverses the shortlist, recording the query it was asked to rank against.

    Reversing makes any reordering unmistakably the reranker's; the recorded
    query is what pins "rank against the task, not the rewrite".
    """

    def __init__(self) -> None:
        self.queries: list[str] = []

    def rerank(
        self, query: str, results: Sequence[SearchResult], top_n: int = 5
    ) -> tuple[SearchResult, ...]:
        self.queries.append(query)
        return tuple(reversed(tuple(results)))[:top_n]


@dataclass(frozen=True, slots=True)
class StructuredCall:
    """One recorded call to :meth:`ScriptedProvider.structured`."""

    prompt: str
    schema: type[BaseModel]
    system: str | None


class ScriptedProvider(LLMProvider):
    """Answers from a queue, and fails loudly when the queue runs dry.

    Overriding ``complete`` and ``structured`` rather than supplying a chat
    model keeps the tests about agent behaviour: what the model returns is the
    input, not something to be extracted from a fake LangChain object.
    """

    def __init__(
        self,
        *,
        completions: Sequence[str] = (),
        structured_responses: Sequence[BaseModel] = (),
    ) -> None:
        self._completions = list(completions)
        self._structured = list(structured_responses)
        self.complete_calls: list[tuple[str, str | None]] = []
        self.structured_calls: list[StructuredCall] = []

    @property
    def name(self) -> str:
        return "scripted"

    @property
    def model_id(self) -> str:
        return "scripted-model"

    @property
    def supports_tools(self) -> bool:
        return False

    @property
    def chat_model(self) -> BaseChatModel:  # pragma: no cover - never reached
        raise AssertionError("Agents must go through complete()/structured().")

    def validate(self) -> None:
        return None

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        self.complete_calls.append((prompt, system))
        if not self._completions:
            raise AssertionError("The agent asked for more completions than were scripted.")
        return self._completions.pop(0)

    def structured(
        self,
        prompt: str,
        schema: type[SchemaT],
        *,
        system: str | None = None,
    ) -> SchemaT:
        self.structured_calls.append(StructuredCall(prompt=prompt, schema=schema, system=system))
        if not self._structured:
            raise AssertionError(
                f"The agent asked for a {schema.__name__} beyond the scripted responses."
            )
        response = self._structured.pop(0)
        if not isinstance(response, schema):
            raise AssertionError(
                f"Script returned {type(response).__name__} where the agent wanted "
                f"{schema.__name__}."
            )
        return response


class StubRetrievalAgent(RetrievalAgent):
    """Answers with a scripted finding per sub-task.

    Subclasses the real agent so mypy holds the signature, but replaces
    ``run`` outright: the orchestrator tests are about fan-out, merging and
    failure handling, and scripting the agent's internal loop through them
    would make a break ambiguous about which layer moved.
    """

    def __init__(
        self,
        by_task: dict[str, Sequence[SearchResult]] | None = None,
        *,
        default: Sequence[SearchResult] = (),
        fail_on: Sequence[str] = (),
        error: Exception | None = None,
        sufficient: bool = True,
    ) -> None:
        self._by_task = {task: tuple(found) for task, found in (by_task or {}).items()}
        self._default = tuple(default)
        self._fail_on = set(fail_on)
        self._error = error or RuntimeError("retrieval backend unavailable")
        self._sufficient = sufficient
        self.tasks: list[str] = []
        self.filters: list[tuple[str, ...] | None] = []
        """The corpus filter each call was restricted to. The literature review
        crew's whole shape depends on this being one paper per branch."""

    def run(
        self,
        task: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Finding:
        self.tasks.append(task)
        self.filters.append(tuple(document_checksums) if document_checksums else None)
        if task in self._fail_on:
            raise self._error
        found = self._by_task.get(task, self._default)
        return Finding(
            task=task,
            queries=(task,),
            passages=found,
            sufficient=self._sufficient and bool(found),
        )


class FakePaperRepository(PaperRepository):
    """An in-memory ``paper`` table, keyed the way the real one is queried."""

    def __init__(self) -> None:
        super().__init__(_NO_SESSION)
        self.papers: list[models.Paper] = []

    def add(
        self,
        *,
        checksum: str,
        title: str | None = "A Paper",
        authors: Sequence[str] = ("Ada",),
        year: int | None = 2026,
        doi: str | None = "10.1000/x",
        abstract: str | None = "An abstract.",
        page_count: int = 9,
    ) -> models.Paper:
        paper = models.Paper(
            id=uuid.uuid4(),
            checksum=checksum,
            title=title,
            abstract=abstract,
            doi=doi,
            year=year,
            authors=list(authors),
            keywords=[],
            storage_path=f"{checksum}.pdf",
            page_count=page_count,
            status=models.PaperStatus.READY,
        )
        self.papers.append(paper)
        return paper

    def get_by_checksum(self, checksum: str) -> models.Paper | None:
        return next((paper for paper in self.papers if paper.checksum == checksum), None)

    def get(self, paper_id: uuid.UUID) -> models.Paper | None:
        return next((paper for paper in self.papers if paper.id == paper_id), None)

    def create(self, document: Document, *, storage_path: str) -> models.Paper:  # pragma: no cover
        raise NotImplementedError("The agent layer never writes papers.")

    def set_status(  # pragma: no cover
        self, paper: models.Paper, status: models.PaperStatus
    ) -> None:
        raise NotImplementedError("The agent layer never writes papers.")

    def delete(self, paper_id: uuid.UUID) -> bool:  # pragma: no cover
        raise NotImplementedError("The agent layer never writes papers.")


class FakeUnitOfWork:
    """One persistent fake paper repository, reopened per transaction."""

    def __init__(self) -> None:
        self.papers = FakePaperRepository()
        self.transactions = 0

    @contextmanager
    def __call__(self) -> Iterator[UnitOfWork]:
        self.transactions += 1
        yield UnitOfWork(
            papers=self.papers,
            chunks=cast(ChunkRepository, None),
            index_versions=cast(IndexVersionRepository, None),
            experiments=cast(ExperimentRepository, None),
        )
