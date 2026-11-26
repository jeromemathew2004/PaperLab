"""A test application with every external dependency replaced.

The API is a thin HTTP layer, so its tests should fail for HTTP reasons -- a
wrong status code, a missing header, a body that does not match the schema --
and never because Postgres, Redis or a model server was unavailable. Every
dependency is therefore overridden with an in-memory stand-in, and each
stand-in subclasses or matches the real interface so mypy catches drift.

The fixtures return the stubs as well as the client, so a test can assert on
what the API *did* -- which job it enqueued, which checksum it deleted -- rather
than only on what it returned.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.config import ApiSettings
from api.dependencies import (
    get_api_settings,
    get_app_settings,
    get_engine,
    get_job_service,
    get_judge,
    get_unit_of_work,
    get_vector_store,
)
from api.main import create_app
from core.chunking.chunk import Chunk as DomainChunk
from core.chunking.chunk import make_chunk_id
from core.db import models
from core.db.repositories import (
    ChunkRepository,
    ExperimentRepository,
    IndexVersionRepository,
    PaperRepository,
)
from core.db.unit_of_work import UnitOfWork
from core.evaluation.generation import ClaimJudgement, FaithfulnessJudgement, RelevanceJudgement
from core.generation.answer import Answer
from core.generation.citations import extract_citations
from core.jobs import JobRecord
from core.llm.base import LLMProvider
from core.parser.document import Document, SectionKind
from core.retrieval.vector_store.base import SearchResult
from core.services import AppSettings
from core.trace import TraceEvent

API_KEY = "test-key"
CHECKSUM = "a" * 64
_NO_SESSION = cast(Session, None)
SchemaT = TypeVar("SchemaT", bound=BaseModel)


def make_paper(
    *,
    checksum: str = CHECKSUM,
    title: str | None = "Attention Is All You Need",
    status: models.PaperStatus = models.PaperStatus.READY,
    storage_path: str | None = None,
) -> models.Paper:
    return models.Paper(
        id=uuid.uuid4(),
        checksum=checksum,
        title=title,
        abstract="An abstract.",
        doi="10.1000/x",
        year=2017,
        authors=["Ada", "Grace"],
        keywords=["attention"],
        storage_path=storage_path if storage_path is not None else f"{checksum}.pdf",
        page_count=11,
        status=status,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


def make_chunk_row(paper_id: uuid.UUID, index: int = 0) -> models.Chunk:
    return models.Chunk(
        id=make_chunk_id(CHECKSUM, index),
        paper_id=paper_id,
        chunk_index=index,
        text=f"Passage {index}.",
        page_number=index + 1,
        section=SectionKind.METHODOLOGY,
        section_title="Methods",
    )


def make_answer(*, text: str = "Self-attention does [1].") -> Answer:
    chunk = DomainChunk(
        id=make_chunk_id(CHECKSUM, 0),
        document_checksum=CHECKSUM,
        index=0,
        text="Self-attention gives a constant path length.",
        page_number=3,
        section=SectionKind.METHODOLOGY,
        section_title="Methods",
    )
    result = SearchResult(chunk=chunk, score=0.91)
    # Resolved from the text rather than hard-coded, so a fixture asking for an
    # uncited answer actually gets one instead of a contradiction.
    citations = extract_citations(text, (result,))
    return Answer(
        question="How?",
        text=text,
        citations=citations,
        retrieved_chunks=(result,),
        reranked_chunks=(result,),
        final_prompt="Passages:\n[1] ...\n\nQuestion: How?",
        trace=(TraceEvent(agent="orchestrator", step="plan", detail={"tasks": "1"}),),
        metadata={"pipeline": "linear", "model": "stub"},
    )


class FakePaperRepository(PaperRepository):
    """An in-memory ``paper`` table."""

    def __init__(self, papers: list[models.Paper] | None = None) -> None:
        super().__init__(_NO_SESSION)
        self.papers = papers if papers is not None else []
        self.deleted: list[uuid.UUID] = []

    def get_by_checksum(self, checksum: str) -> models.Paper | None:
        return next((p for p in self.papers if p.checksum == checksum), None)

    def get(self, paper_id: uuid.UUID) -> models.Paper | None:
        return next((p for p in self.papers if p.id == paper_id), None)

    def list(self, *, limit: int = 20, offset: int = 0) -> list[models.Paper]:
        return self.papers[offset : offset + limit]

    def count(self) -> int:
        return len(self.papers)

    def create(self, document: Document, *, storage_path: str) -> models.Paper:  # pragma: no cover
        raise NotImplementedError("The API never writes papers; a worker does.")

    def set_status(  # pragma: no cover
        self, paper: models.Paper, status: models.PaperStatus
    ) -> None:
        raise NotImplementedError("The API never writes papers; a worker does.")

    def delete(self, paper_id: uuid.UUID) -> bool:
        found = self.get(paper_id)
        if found is None:
            return False
        self.papers.remove(found)
        self.deleted.append(paper_id)
        return True


class FakeChunkRepository(ChunkRepository):
    """An in-memory ``chunk`` table."""

    def __init__(self, chunks: list[models.Chunk] | None = None) -> None:
        super().__init__(_NO_SESSION)
        self.chunks = chunks if chunks is not None else []

    def replace_for_paper(  # pragma: no cover
        self, paper_id: uuid.UUID, chunks: Sequence[DomainChunk]
    ) -> int:
        raise NotImplementedError("The API never writes chunks; a worker does.")

    def list_for_paper(
        self,
        paper_id: uuid.UUID,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[models.Chunk]:
        owned = [c for c in self.chunks if c.paper_id == paper_id][offset:]
        return owned if limit is None else owned[:limit]

    def count_for_paper(self, paper_id: uuid.UUID) -> int:
        return len([c for c in self.chunks if c.paper_id == paper_id])


class FakeExperimentRepository(ExperimentRepository):
    """An in-memory ``experiment``/``evaluation`` table."""

    def __init__(self) -> None:
        super().__init__(_NO_SESSION)
        self.experiments: dict[uuid.UUID, models.Experiment] = {}
        self.evaluations: dict[uuid.UUID, models.Evaluation] = {}

    def create(self, *, pipeline_config: dict[str, object], dataset_ref: str) -> models.Experiment:
        experiment = models.Experiment(
            id=uuid.uuid4(),
            pipeline_config=pipeline_config,
            dataset_ref=dataset_ref,
            created_at=datetime.now(UTC),
        )
        self.experiments[experiment.id] = experiment
        return experiment

    def get(self, experiment_id: uuid.UUID) -> models.Experiment | None:
        return self.experiments.get(experiment_id)

    def list(self, *, limit: int = 20, offset: int = 0) -> list[models.Experiment]:
        ordered = sorted(self.experiments.values(), key=lambda e: e.created_at, reverse=True)
        return ordered[offset : offset + limit]

    def count(self) -> int:
        return len(self.experiments)

    def record_evaluation(
        self, experiment_id: uuid.UUID, *, metrics: dict[str, Any]
    ) -> models.Evaluation:
        evaluation = models.Evaluation(
            id=uuid.uuid4(),
            experiment_id=experiment_id,
            metrics=metrics,
            created_at=datetime.now(UTC),
        )
        self.evaluations[experiment_id] = evaluation
        return evaluation

    def get_evaluation(self, experiment_id: uuid.UUID) -> models.Evaluation | None:
        return self.evaluations.get(experiment_id)


class FakeUnitOfWork:
    """One persistent set of fake repositories, reopened per transaction."""

    def __init__(self) -> None:
        self.papers = FakePaperRepository()
        self.chunks = FakeChunkRepository()
        self.experiments = FakeExperimentRepository()
        self.transactions = 0

    @contextmanager
    def __call__(self) -> Iterator[UnitOfWork]:
        self.transactions += 1
        yield UnitOfWork(
            papers=self.papers,
            chunks=self.chunks,
            index_versions=cast(IndexVersionRepository, None),
            experiments=self.experiments,
        )


@dataclass
class FakeJobService:
    """Records what was enqueued instead of touching Redis."""

    jobs: dict[uuid.UUID, JobRecord] = field(default_factory=dict)
    enqueued: list[tuple[models.JobType, str, tuple[object, ...]]] = field(default_factory=list)

    def enqueue(
        self,
        job_type: models.JobType,
        function_path: str,
        *args: object,
        detail: dict[str, str] | None = None,
        timeout: int = 0,
    ) -> JobRecord:
        record = JobRecord(
            id=uuid.uuid4(),
            type=job_type,
            status=models.JobStatus.QUEUED,
            result_ref=None,
            error=None,
            detail=dict(detail or {}),
            created_at=datetime.now(UTC),
            completed_at=None,
        )
        self.jobs[record.id] = record
        self.enqueued.append((job_type, function_path, args))
        return record

    def get(self, job_id: uuid.UUID) -> JobRecord | None:
        return self.jobs.get(job_id)


class FakeVectorStore:
    """Records the documents it was told to delete."""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete_document(self, document_checksum: str) -> int:
        self.deleted.append(document_checksum)
        return 1


class StubEngine:
    """Answers with a fixed :class:`Answer`, or raises."""

    def __init__(self, answer: Answer | Exception | None = None) -> None:
        self._answer = answer if answer is not None else make_answer()
        self.strategy_name = "linear"
        self.questions: list[str] = []

    def ask(self, question: str, **kwargs: object) -> Answer:
        self.questions.append(question)
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


class StubJudge(LLMProvider):
    """Scores every claim supported and every answer fully relevant, unless
    told otherwise. A canned responder rather than a scripted queue
    (``ScriptedProvider``, ``tests/unit/agents/stubs.py``): this is a harness
    default many unrelated tests call once each, and a queue that raises on
    exhaustion is the wrong shape for that -- tests that care about a specific
    score construct their own instance instead.
    """

    def __init__(self, *, supported: bool = True, grade: int = 2) -> None:
        self._supported = supported
        self._grade = grade
        self.calls: list[tuple[str, type]] = []

    @property
    def name(self) -> str:
        return "stub-judge"

    @property
    def model_id(self) -> str:
        return "stub"

    @property
    def supports_tools(self) -> bool:
        return False

    @property
    def chat_model(self) -> BaseChatModel:  # pragma: no cover - never reached
        raise AssertionError("The judge must go through structured(), not chat_model.")

    def validate(self) -> None:
        return None

    def structured(
        self, prompt: str, schema: type[SchemaT], *, system: str | None = None
    ) -> SchemaT:
        self.calls.append((prompt, schema))
        if schema is FaithfulnessJudgement:
            built: BaseModel = FaithfulnessJudgement(
                claims=[ClaimJudgement(claim="stub claim", supported=self._supported)]
            )
        elif schema is RelevanceJudgement:
            built = RelevanceJudgement(grade=self._grade)
        else:  # pragma: no cover
            raise AssertionError(f"StubJudge was asked for an unexpected schema: {schema}")
        return cast(SchemaT, built)


@dataclass
class Harness:
    """The application under test, with handles on everything it depends on."""

    app: FastAPI
    client: TestClient
    uow: FakeUnitOfWork
    jobs: FakeJobService
    engine: StubEngine
    judge: StubJudge
    vector_store: FakeVectorStore
    settings: ApiSettings


@contextmanager
def build_harness(settings: ApiSettings) -> Iterator[Harness]:
    """Build an app for ``settings`` with every external dependency replaced.

    Overriding is not optional. Without it ``get_engine`` builds a real engine,
    which loads embedding weights from disk and reaches for a model server --
    turning a unit test into a slow integration test that fails for reasons
    nothing in this directory is about.
    """
    app = create_app(settings)

    uow = FakeUnitOfWork()
    jobs = FakeJobService()
    engine = StubEngine()
    judge = StubJudge()
    store = FakeVectorStore()
    app_settings = AppSettings()

    app.dependency_overrides[get_api_settings] = lambda: settings
    # A lambda, not the class: FastAPI introspects a callable dependency's
    # signature, and BaseSettings' own __init__ parameters are not resolvable
    # as request parameters.
    app.dependency_overrides[get_app_settings] = lambda: app_settings
    app.dependency_overrides[get_unit_of_work] = lambda: uow
    app.dependency_overrides[get_job_service] = lambda: jobs
    app.dependency_overrides[get_engine] = lambda: engine
    app.dependency_overrides[get_judge] = lambda: judge
    app.dependency_overrides[get_vector_store] = lambda: store

    with TestClient(app) as client:
        client.headers["X-API-Key"] = API_KEY
        yield Harness(
            app=app,
            client=client,
            uow=uow,
            jobs=jobs,
            engine=engine,
            judge=judge,
            vector_store=store,
            settings=settings,
        )


def make_settings(tmp_path: Path, **overrides: object) -> ApiSettings:
    """The default test configuration, with any field overridden."""
    fields: dict[str, object] = {
        "api_key": API_KEY,
        "upload_dir": tmp_path / "uploads",
        "max_upload_mb": 1.0,
        "rate_limit_per_minute": 1000,
    }
    fields.update(overrides)
    return ApiSettings(**fields)  # type: ignore[arg-type]


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[Harness]:
    """The app under test, with handles on everything it depends on."""
    with build_harness(make_settings(tmp_path)) as built:
        yield built
