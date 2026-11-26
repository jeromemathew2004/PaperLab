"""Unit tests for :class:`IngestionService`, with no database.

The interesting behaviour here is *ordering and failure handling* across two
stores that cannot share a transaction, and none of it needs real SQL to test.
The fakes below stand in for the repositories; the SQL they replace is covered
by ``tests/integration/test_persistence.py`` against a live PostgreSQL.

Each fake subclasses the repository it replaces, so mypy verifies the stand-in
still matches the real signature -- a fake that silently drifts from the
interface would make these tests pass while production breaks.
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
from core.ingestion import IngestionService
from core.parser.document import Document, Page, PaperMetadata, Section, SectionKind, TextBlock
from core.parser.loader import DocumentLoader
from core.retrieval.vector_store.base import SearchResult, VectorStore
from tests.fixtures.embedder import KeywordEmbedder

CHECKSUM = "a" * 64
_NO_SESSION = cast(Session, None)


def make_document(checksum: str = CHECKSUM) -> Document:
    block = TextBlock(text="alpha methods text", page_number=1)
    return Document(
        checksum=checksum,
        source_path=Path("paper.pdf"),
        pages=(Page(number=1, text="alpha methods text"),),
        sections=(Section(kind=SectionKind.METHODOLOGY, title="Methods", blocks=(block,)),),
        metadata=PaperMetadata(title="A Paper", authors=("Ada",), year=2026),
    )


def make_chunks(count: int = 2) -> tuple[Chunk, ...]:
    return tuple(
        Chunk(
            id=make_chunk_id(CHECKSUM, i),
            document_checksum=CHECKSUM,
            index=i,
            text=f"alpha chunk {i}",
            page_number=1,
            section=SectionKind.METHODOLOGY,
            section_title="Methods",
        )
        for i in range(count)
    )


class FakeLoader(DocumentLoader):
    def __init__(self, document: Document | None = None, error: Exception | None = None) -> None:
        self._document = document or make_document()
        self._error = error
        self.calls = 0

    def load(self, path: Path) -> Document:
        self.calls += 1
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
    """Records what was indexed, and can be told to fail."""

    def __init__(self, *, fail: bool = False, collection: str = "fake::v1") -> None:
        self._embedder = KeywordEmbedder()
        self._collection = collection
        self._fail = fail
        self.added: list[Chunk] = []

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
        return 0

    def count(self) -> int:
        return len(self.added)

    def drop(self) -> None:
        self.added.clear()


class FakePaperRepository(PaperRepository):
    def __init__(self) -> None:
        super().__init__(_NO_SESSION)
        self.papers: dict[uuid.UUID, models.Paper] = {}

    def get_by_checksum(self, checksum: str) -> models.Paper | None:
        return next((p for p in self.papers.values() if p.checksum == checksum), None)

    def get(self, paper_id: uuid.UUID) -> models.Paper | None:
        return self.papers.get(paper_id)

    def create(self, document: Document, *, storage_path: str) -> models.Paper:
        paper = models.Paper(
            id=uuid.uuid4(),
            checksum=document.checksum,
            title=document.metadata.title,
            abstract=document.metadata.abstract,
            doi=document.metadata.doi,
            year=document.metadata.year,
            authors=list(document.metadata.authors),
            keywords=list(document.metadata.keywords),
            storage_path=storage_path,
            page_count=document.page_count,
            status=models.PaperStatus.PROCESSING,
        )
        self.papers[paper.id] = paper
        return paper

    def set_status(self, paper: models.Paper, status: models.PaperStatus) -> None:
        paper.status = status

    def delete(self, paper_id: uuid.UUID) -> bool:
        return self.papers.pop(paper_id, None) is not None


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
        raise NotImplementedError("Not needed by the ingestion path.")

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

    def __init__(self) -> None:
        self.papers = FakePaperRepository()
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
def uow() -> FakeUnitOfWork:
    return FakeUnitOfWork()


def build_service(
    uow: FakeUnitOfWork,
    *,
    loader: FakeLoader | None = None,
    chunker: FakeChunker | None = None,
    store: FakeVectorStore | None = None,
) -> IngestionService:
    return IngestionService(
        loader=loader or FakeLoader(),
        chunker=chunker or FakeChunker(),
        vector_store=store or FakeVectorStore(),
        unit_of_work=uow,
    )


class TestSuccessfulIngestion:
    def test_writes_paper_chunks_and_vectors(self, uow: FakeUnitOfWork) -> None:
        store = FakeVectorStore()
        result = build_service(uow, store=store).ingest(Path("paper.pdf"))

        assert result.chunk_count == 2
        assert result.deduplicated is False
        assert uow.chunks.count_for_paper(result.paper_id) == 2
        assert len(store.added) == 2

    def test_marks_the_paper_ready(self, uow: FakeUnitOfWork) -> None:
        result = build_service(uow).ingest(Path("paper.pdf"))
        assert uow.papers.papers[result.paper_id].status is models.PaperStatus.READY

    def test_records_the_index_version(self, uow: FakeUnitOfWork) -> None:
        build_service(uow, store=FakeVectorStore(collection="fake::v3")).ingest(Path("p.pdf"))

        row = uow.index_versions.rows["fake::v3"]
        assert row.embedding_model == "fake"
        assert row.embedding_model_id == "test/fake"
        assert row.version == "v3", "version is the half after '::' in the collection name"
        assert row.dimension == 4

    def test_stores_extracted_metadata(self, uow: FakeUnitOfWork) -> None:
        result = build_service(uow).ingest(Path("paper.pdf"))
        paper = uow.papers.papers[result.paper_id]
        assert paper.title == "A Paper"
        assert paper.authors == ["Ada"]
        assert paper.year == 2026

    def test_defaults_storage_path_to_the_source(self, uow: FakeUnitOfWork) -> None:
        result = build_service(uow).ingest(Path("some/paper.pdf"))
        assert uow.papers.papers[result.paper_id].storage_path == str(Path("some/paper.pdf"))

    def test_honours_an_explicit_storage_path(self, uow: FakeUnitOfWork) -> None:
        result = build_service(uow).ingest(Path("p.pdf"), storage_path="/uploads/abc.pdf")
        assert uow.papers.papers[result.paper_id].storage_path == "/uploads/abc.pdf"


class TestDeduplication:
    def test_returns_early_for_an_already_ready_paper(self, uow: FakeUnitOfWork) -> None:
        service = build_service(uow)
        first = service.ingest(Path("paper.pdf"))

        chunker = FakeChunker()
        store = FakeVectorStore()
        second = build_service(uow, chunker=chunker, store=store).ingest(Path("paper.pdf"))

        assert second.deduplicated is True
        assert second.paper_id == first.paper_id
        assert second.chunk_count == 2
        assert chunker.calls == 0, "must not re-chunk"
        assert store.added == [], "must not re-embed"

    def test_reprocesses_a_failed_paper(self, uow: FakeUnitOfWork) -> None:
        """A previous failure must not be mistaken for a completed ingestion."""
        with pytest.raises(RuntimeError):
            build_service(uow, store=FakeVectorStore(fail=True)).ingest(Path("paper.pdf"))

        result = build_service(uow).ingest(Path("paper.pdf"))
        assert result.deduplicated is False
        assert uow.papers.papers[result.paper_id].status is models.PaperStatus.READY

    def test_reuses_the_existing_row_rather_than_inserting_a_duplicate(
        self, uow: FakeUnitOfWork
    ) -> None:
        with pytest.raises(RuntimeError):
            build_service(uow, store=FakeVectorStore(fail=True)).ingest(Path("paper.pdf"))
        build_service(uow).ingest(Path("paper.pdf"))
        assert len(uow.papers.papers) == 1


class TestFailureHandling:
    def test_vector_store_failure_marks_the_paper_failed(self, uow: FakeUnitOfWork) -> None:
        """The paper must never be left claiming 'ready' with no vectors behind it."""
        with pytest.raises(RuntimeError, match="embedding backend unavailable"):
            build_service(uow, store=FakeVectorStore(fail=True)).ingest(Path("paper.pdf"))

        statuses = [p.status for p in uow.papers.papers.values()]
        assert statuses == [models.PaperStatus.FAILED]

    def test_chunks_survive_a_vector_store_failure(self, uow: FakeUnitOfWork) -> None:
        """Postgres commits before the vector write, so the record is durable."""
        with pytest.raises(RuntimeError):
            build_service(uow, store=FakeVectorStore(fail=True)).ingest(Path("paper.pdf"))

        paper_id = next(iter(uow.papers.papers))
        assert uow.chunks.count_for_paper(paper_id) == 2

    def test_a_loader_failure_writes_nothing(self, uow: FakeUnitOfWork) -> None:
        loader = FakeLoader(error=ValueError("encrypted PDF"))
        with pytest.raises(ValueError, match="encrypted PDF"):
            build_service(uow, loader=loader).ingest(Path("paper.pdf"))

        assert uow.papers.papers == {}
        assert uow.transactions == 0, "must not open a transaction for an unreadable file"


class TestEmptyDocument:
    def test_a_document_that_yields_no_chunks_still_becomes_ready(
        self, uow: FakeUnitOfWork
    ) -> None:
        """Emptiness is a data condition the pipeline reports, not an error."""
        result = build_service(uow, chunker=FakeChunker(chunks=())).ingest(Path("paper.pdf"))
        assert result.chunk_count == 0
        assert uow.papers.papers[result.paper_id].status is models.PaperStatus.READY
