"""The Days 6-7 checkpoint: a PDF ingests end to end into Postgres *and* Chroma.

Every Week 1 module participates for real -- ``PdfLoader`` parses an actual
generated PDF, ``RecursiveChunker`` splits it, ``ChromaVectorStore`` indexes it,
and the repositories persist it. Only the embedder is a stand-in
(:class:`tests.fixtures.embedder.KeywordEmbedder`), because what this test is
proving is that the wiring holds; that the real checkpoints embed correctly is
already covered by ``tests/integration/test_embeddings.py``, and downloading
weights here would add minutes to CI for no extra signal.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.chunking.recursive import RecursiveChunker
from core.db import models
from core.db.repositories import ChunkRepository, IndexVersionRepository, PaperRepository
from core.db.session import session_scope
from core.db.unit_of_work import sqlalchemy_unit_of_work
from core.ingestion import IngestionService
from core.parser.loader import PdfLoader
from core.retrieval.vector_store.chroma import ChromaVectorStore
from tests.fixtures.embedder import KeywordEmbedder
from tests.fixtures.pdf_builder import write_paper_pdf

pytestmark = [pytest.mark.integration, pytest.mark.postgres]


@pytest.fixture
def paper_pdf(tmp_path: Path) -> Path:
    return write_paper_pdf(
        tmp_path / "paper.pdf",
        title="Attention Is All You Need",
        author="Vaswani; Shazeer",
    )


@pytest.fixture
def service(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> tuple[IngestionService, ChromaVectorStore]:
    store = ChromaVectorStore(KeywordEmbedder(), persist_directory=str(tmp_path / "chroma"))
    ingestion = IngestionService(
        loader=PdfLoader(),
        chunker=RecursiveChunker(),
        vector_store=store,
        unit_of_work=sqlalchemy_unit_of_work(session_factory),
    )
    return ingestion, store


class TestEndToEndIngestion:
    def test_a_pdf_lands_in_both_stores(
        self,
        service: tuple[IngestionService, ChromaVectorStore],
        session_factory: sessionmaker[Session],
        paper_pdf: Path,
    ) -> None:
        ingestion, store = service
        result = ingestion.ingest(paper_pdf)

        assert result.chunk_count > 0
        assert result.deduplicated is False

        # Postgres
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).get(result.paper_id)
            assert paper is not None
            assert paper.status is models.PaperStatus.READY
            assert paper.checksum == result.checksum
            assert paper.page_count > 0
            assert ChunkRepository(session).count_for_paper(result.paper_id) == result.chunk_count

        # Chroma
        assert store.count() == result.chunk_count

    def test_chunk_ids_match_across_both_stores(
        self,
        service: tuple[IngestionService, ChromaVectorStore],
        session_factory: sessionmaker[Session],
        paper_pdf: Path,
    ) -> None:
        """The reconciliation guarantee: no mapping table needed between them."""
        ingestion, store = service
        result = ingestion.ingest(paper_pdf)

        with session_scope(session_factory) as session:
            postgres_ids = {c.id for c in ChunkRepository(session).list_for_paper(result.paper_id)}

        hits = store.search("attention", k=result.chunk_count)
        assert {hit.chunk.id for hit in hits} <= postgres_ids
        assert len(hits) > 0

    def test_index_version_is_recorded(
        self,
        service: tuple[IngestionService, ChromaVectorStore],
        session_factory: sessionmaker[Session],
        paper_pdf: Path,
    ) -> None:
        ingestion, store = service
        ingestion.ingest(paper_pdf)

        with session_scope(session_factory) as session:
            row = IndexVersionRepository(session).get_by_collection_name(store.collection_name)
            assert row is not None
            assert row.embedding_model == store.embedder.name
            assert row.dimension == store.embedder.dimension

    def test_reingesting_the_same_pdf_deduplicates(
        self,
        service: tuple[IngestionService, ChromaVectorStore],
        session_factory: sessionmaker[Session],
        paper_pdf: Path,
    ) -> None:
        ingestion, store = service
        first = ingestion.ingest(paper_pdf)
        second = ingestion.ingest(paper_pdf)

        assert second.deduplicated is True
        assert second.paper_id == first.paper_id
        assert store.count() == first.chunk_count, "vectors must not be duplicated"

    def test_retrieved_chunks_carry_citable_provenance(
        self,
        service: tuple[IngestionService, ChromaVectorStore],
        paper_pdf: Path,
    ) -> None:
        """A search hit must be citable without reading Postgres."""
        ingestion, store = service
        ingestion.ingest(paper_pdf)

        hit = store.search("attention", k=1)[0]
        assert hit.chunk.page_number >= 1
        assert hit.chunk.document_checksum
        assert hit.chunk.text
