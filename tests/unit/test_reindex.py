"""Unit tests for :mod:`core.reindex`, with no database.

Mirrors ``tests/unit/test_ingestion.py``'s fake-based style: the interesting
behaviour is ordering and failure handling across two stores that cannot
share a transaction, and none of it needs real SQL. Each fake subclasses the
repository it replaces, so mypy verifies the stand-in still matches the real
signature.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy.orm import Session

from core.chunking.chunk import Chunk, make_chunk_id
from core.chunking.chunker import Chunker
from core.db import models
from core.db.repositories import (
    ChunkRepository,
    ExperimentRepository,
    IndexVersionRepository,
    PaperRepository,
)
from core.db.unit_of_work import UnitOfWork
from core.parser.document import Document, Page, PaperMetadata, Section, SectionKind, TextBlock
from core.parser.loader import DocumentLoader
from core.reindex import PaperNotFoundError, refresh_paper, switch_embedding_model
from core.retrieval.vector_store.base import SearchResult, VectorStore
from tests.fixtures.embedder import KeywordEmbedder

CHECKSUM = "a" * 64
_NO_SESSION = cast(Session, None)


def make_document(*, title: str = "New Title", checksum: str = CHECKSUM) -> Document:
    block = TextBlock(text="alpha methods text", page_number=1)
    return Document(
        checksum=checksum,
        source_path=Path("paper.pdf"),
        pages=(Page(number=1, text="alpha methods text"),),
        sections=(Section(kind=SectionKind.METHODOLOGY, title="Methods", blocks=(block,)),),
        metadata=PaperMetadata(title=title, authors=("Ada",), year=2026),
    )


def make_chunks(count: int = 2, *, checksum: str = CHECKSUM) -> tuple[Chunk, ...]:
    return tuple(
        Chunk(
            id=make_chunk_id(checksum, i),
            document_checksum=checksum,
            index=i,
            text=f"alpha chunk {i}",
            page_number=1,
            section=SectionKind.METHODOLOGY,
            section_title="Methods",
        )
        for i in range(count)
    )


def make_paper(
    *,
    paper_id: uuid.UUID | None = None,
    title: str = "Old Title",
    checksum: str = CHECKSUM,
    storage_path: str = "stored/paper.pdf",
    status: models.PaperStatus = models.PaperStatus.READY,
) -> models.Paper:
    return models.Paper(
        id=paper_id or uuid.uuid4(),
        checksum=checksum,
        title=title,
        abstract=None,
        doi=None,
        year=2014,
        venue=None,
        authors=["Old Author"],
        keywords=[],
        storage_path=storage_path,
        page_count=1,
        status=status,
    )


class FakeLoader(DocumentLoader):
    def __init__(self, document: Document | None = None, error: Exception | None = None) -> None:
        self._document = document or make_document()
        self._error = error
        self.paths: list[Path] = []

    def load(self, path: Path) -> Document:
        self.paths.append(path)
        if self._error is not None:
            raise self._error
        return self._document


class FakeChunker(Chunker):
    def __init__(self, chunks: Sequence[Chunk] | None = None) -> None:
        self._chunks = tuple(chunks) if chunks is not None else make_chunks()
        self.calls = 0

    def chunk(self, document: Document) -> tuple[Chunk, ...]:
        self.calls += 1
        return self._chunks


class FakeVectorStore(VectorStore):
    """Records what was added and deleted, and can be told to fail."""

    def __init__(
        self, *, fail: bool = False, collection: str = "fake::v1", model_name: str = "fake"
    ) -> None:
        self._embedder = KeywordEmbedder(name=model_name)
        self._collection = collection
        self._fail = fail
        self.added: list[Chunk] = []
        self.deleted: list[str] = []

    @property
    def embedder(self) -> KeywordEmbedder:
        return self._embedder

    @property
    def collection_name(self) -> str:
        return self._collection

    def add(self, chunks: Sequence[Chunk]) -> int:
        if self._fail:
            raise RuntimeError("embedding backend unavailable")
        self.added.extend(chunks)
        return len(chunks)

    def search(self, query: str, k: int = 10, **kwargs: object) -> tuple[SearchResult, ...]:
        return ()

    def search_by_vector(
        self, vector: tuple[float, ...], k: int = 10, **kwargs: object
    ) -> tuple[SearchResult, ...]:
        return ()

    def delete_document(self, document_checksum: str) -> int:
        self.deleted.append(document_checksum)
        return 0

    def count(self) -> int:
        return len(self.added)

    def drop(self) -> None:
        self.added.clear()


class FakePaperRepository(PaperRepository):
    def __init__(self, papers: Sequence[models.Paper] = ()) -> None:
        super().__init__(_NO_SESSION)
        self.papers: dict[uuid.UUID, models.Paper] = {p.id: p for p in papers}

    def get_by_checksum(self, checksum: str) -> models.Paper | None:
        return next((p for p in self.papers.values() if p.checksum == checksum), None)

    def get(self, paper_id: uuid.UUID) -> models.Paper | None:
        return self.papers.get(paper_id)

    def create(self, document: Document, *, storage_path: str) -> models.Paper:  # pragma: no cover
        raise NotImplementedError("Reindex never creates a paper.")

    def set_status(self, paper: models.Paper, status: models.PaperStatus) -> None:
        paper.status = status

    def update_metadata(self, paper: models.Paper, document: Document) -> None:
        metadata = document.metadata
        paper.title = metadata.title
        paper.abstract = metadata.abstract
        paper.doi = metadata.doi
        paper.year = metadata.year
        paper.venue = metadata.venue
        paper.authors = list(metadata.authors)
        paper.keywords = list(metadata.keywords)
        paper.page_count = document.page_count

    def delete(self, paper_id: uuid.UUID) -> bool:  # pragma: no cover
        raise NotImplementedError("Reindex never deletes a paper.")


class FakeChunkRepository(ChunkRepository):
    def __init__(self) -> None:
        super().__init__(_NO_SESSION)
        self.by_paper: dict[uuid.UUID, list[Chunk]] = {}

    def replace_for_paper(self, paper_id: uuid.UUID, chunks: Sequence[Chunk]) -> int:
        self.by_paper[paper_id] = list(chunks)
        return len(chunks)

    def list_for_paper(  # pragma: no cover
        self,
        paper_id: uuid.UUID,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[models.Chunk]:
        raise NotImplementedError("Not needed by the reindex path.")

    def list_domain_for_paper(self, paper_id: uuid.UUID, *, document_checksum: str) -> list[Chunk]:
        return list(self.by_paper.get(paper_id, []))

    def count_for_paper(self, paper_id: uuid.UUID) -> int:
        return len(self.by_paper.get(paper_id, []))


class FakeIndexVersionRepository(IndexVersionRepository):
    def __init__(self) -> None:
        super().__init__(_NO_SESSION)
        self.rows: dict[str, models.IndexVersion] = {}

    def get_by_collection_name(self, collection_name: str) -> models.IndexVersion | None:
        return self.rows.get(collection_name)

    def get_or_create(
        self,
        *,
        collection_name: str,
        embedding_model: str,
        embedding_model_id: str,
        version: str,
        dimension: int,
    ) -> models.IndexVersion:
        if collection_name not in self.rows:
            self.rows[collection_name] = models.IndexVersion(
                id=uuid.uuid4(),
                collection_name=collection_name,
                embedding_model=embedding_model,
                embedding_model_id=embedding_model_id,
                version=version,
                dimension=dimension,
            )
        return self.rows[collection_name]


class FakeUnitOfWork:
    """One persistent set of fake repositories, reopened per transaction."""

    def __init__(self, papers: Sequence[models.Paper] = ()) -> None:
        self.papers = FakePaperRepository(papers)
        self.chunks = FakeChunkRepository()
        self.index_versions = FakeIndexVersionRepository()
        self.transactions = 0

    @contextmanager
    def __call__(self) -> Iterator[UnitOfWork]:
        self.transactions += 1
        yield UnitOfWork(
            papers=self.papers,
            chunks=self.chunks,
            index_versions=self.index_versions,
            experiments=cast(ExperimentRepository, None),
        )


@pytest.fixture
def paper() -> models.Paper:
    return make_paper()


@pytest.fixture
def uow(paper: models.Paper) -> FakeUnitOfWork:
    return FakeUnitOfWork([paper])


class TestRefreshPaper:
    def test_rewrites_metadata_from_the_reparsed_document(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        result = refresh_paper(
            paper.id,
            loader=FakeLoader(make_document(title="Fixed Title")),
            chunker=FakeChunker(),
            vector_store=FakeVectorStore(),
            unit_of_work=uow,
        )

        assert uow.papers.papers[paper.id].title == "Fixed Title"
        assert result.chunk_count == 2

    def test_reparses_the_papers_stored_path_not_a_new_upload(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        loader = FakeLoader()
        refresh_paper(
            paper.id,
            loader=loader,
            chunker=FakeChunker(),
            vector_store=FakeVectorStore(),
            unit_of_work=uow,
        )

        assert loader.paths == [Path(paper.storage_path)]

    def test_replaces_the_chunks(self, uow: FakeUnitOfWork, paper: models.Paper) -> None:
        refresh_paper(
            paper.id,
            loader=FakeLoader(),
            chunker=FakeChunker(make_chunks(3)),
            vector_store=FakeVectorStore(),
            unit_of_work=uow,
        )

        assert len(uow.chunks.by_paper[paper.id]) == 3

    def test_deletes_old_vectors_before_adding_new_ones(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        """A re-parse can yield fewer chunks than before; deleting first is what
        keeps a shrunk chunk set from leaving orphaned vectors behind."""
        store = FakeVectorStore()
        refresh_paper(
            paper.id,
            loader=FakeLoader(),
            chunker=FakeChunker(),
            vector_store=store,
            unit_of_work=uow,
        )

        assert store.deleted == [CHECKSUM]
        assert len(store.added) == 2

    def test_marks_the_paper_ready(self, uow: FakeUnitOfWork, paper: models.Paper) -> None:
        refresh_paper(
            paper.id,
            loader=FakeLoader(),
            chunker=FakeChunker(),
            vector_store=FakeVectorStore(),
            unit_of_work=uow,
        )

        assert uow.papers.papers[paper.id].status is models.PaperStatus.READY

    def test_records_the_index_version(self, uow: FakeUnitOfWork, paper: models.Paper) -> None:
        refresh_paper(
            paper.id,
            loader=FakeLoader(),
            chunker=FakeChunker(),
            vector_store=FakeVectorStore(collection="fake::v2"),
            unit_of_work=uow,
        )

        assert "fake::v2" in uow.index_versions.rows

    def test_an_unknown_paper_raises_before_parsing_anything(self, uow: FakeUnitOfWork) -> None:
        loader = FakeLoader()
        with pytest.raises(PaperNotFoundError):
            refresh_paper(
                uuid.uuid4(),
                loader=loader,
                chunker=FakeChunker(),
                vector_store=FakeVectorStore(),
                unit_of_work=uow,
            )

        assert loader.paths == []

    def test_a_vector_store_failure_marks_the_paper_failed(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        with pytest.raises(RuntimeError, match="embedding backend unavailable"):
            refresh_paper(
                paper.id,
                loader=FakeLoader(),
                chunker=FakeChunker(),
                vector_store=FakeVectorStore(fail=True),
                unit_of_work=uow,
            )

        assert uow.papers.papers[paper.id].status is models.PaperStatus.FAILED

    def test_chunks_survive_a_vector_store_failure(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        """Postgres commits before the vector write, so the record is durable --
        the same invariant IngestionService.ingest() protects."""
        with pytest.raises(RuntimeError):
            refresh_paper(
                paper.id,
                loader=FakeLoader(),
                chunker=FakeChunker(),
                vector_store=FakeVectorStore(fail=True),
                unit_of_work=uow,
            )

        assert len(uow.chunks.by_paper[paper.id]) == 2

    def test_a_parser_failure_writes_nothing(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        loader = FakeLoader(error=ValueError("encrypted PDF"))
        original_title = paper.title

        with pytest.raises(ValueError, match="encrypted PDF"):
            refresh_paper(
                paper.id,
                loader=loader,
                chunker=FakeChunker(),
                vector_store=FakeVectorStore(),
                unit_of_work=uow,
            )

        assert uow.papers.papers[paper.id].title == original_title
        assert paper.id not in uow.chunks.by_paper


class TestSwitchEmbeddingModel:
    def test_embeds_the_existing_chunks_into_the_new_collection(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        uow.chunks.by_paper[paper.id] = list(make_chunks(3))
        store = FakeVectorStore(collection="e5-base::v1", model_name="e5-base")

        result = switch_embedding_model(paper.id, vector_store=store, unit_of_work=uow)

        assert len(store.added) == 3
        assert result.collection_name == "e5-base::v1"

    def test_does_not_reparse_or_touch_metadata(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        uow.chunks.by_paper[paper.id] = list(make_chunks())
        original_title = paper.title

        switch_embedding_model(paper.id, vector_store=FakeVectorStore(), unit_of_work=uow)

        assert uow.papers.papers[paper.id].title == original_title

    def test_does_not_touch_the_papers_status(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        """Its current collection is never modified, so there is nothing for a
        transient 'processing' state to protect -- unlike refresh_paper()."""
        uow.chunks.by_paper[paper.id] = list(make_chunks())

        switch_embedding_model(paper.id, vector_store=FakeVectorStore(), unit_of_work=uow)

        assert uow.papers.papers[paper.id].status is models.PaperStatus.READY

    def test_does_not_delete_from_the_current_collection(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        uow.chunks.by_paper[paper.id] = list(make_chunks())
        store = FakeVectorStore()

        switch_embedding_model(paper.id, vector_store=store, unit_of_work=uow)

        assert store.deleted == []

    def test_records_the_index_version_for_the_new_collection(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        uow.chunks.by_paper[paper.id] = list(make_chunks())

        switch_embedding_model(
            paper.id,
            vector_store=FakeVectorStore(collection="e5-base::v1", model_name="e5-base"),
            unit_of_work=uow,
        )

        assert "e5-base::v1" in uow.index_versions.rows

    def test_an_unknown_paper_raises(self, uow: FakeUnitOfWork) -> None:
        with pytest.raises(PaperNotFoundError):
            switch_embedding_model(uuid.uuid4(), vector_store=FakeVectorStore(), unit_of_work=uow)

    def test_a_paper_with_no_chunks_adds_nothing(
        self, uow: FakeUnitOfWork, paper: models.Paper
    ) -> None:
        store = FakeVectorStore()
        result = switch_embedding_model(paper.id, vector_store=store, unit_of_work=uow)

        assert store.added == []
        assert result.chunk_count == 0
