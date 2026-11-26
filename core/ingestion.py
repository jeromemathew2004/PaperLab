"""End-to-end ingestion: a PDF becomes rows in Postgres and vectors in Chroma.

This is the seam where the Week 1 modules finally meet -- validate and parse
(:mod:`core.parser`), split (:mod:`core.chunking`), embed and index
(:mod:`core.retrieval.vector_store`), and record (:mod:`core.db`).

**Two stores, one logical write.** Postgres and Chroma cannot share a
transaction, so the order of operations is the consistency mechanism and
``Paper.status`` is the record of where a partial failure stopped:

1. Postgres commits the paper (``processing``), its chunks, and the index
   version. Committing before the vector write means a crash mid-embed leaves a
   durable, inspectable record rather than nothing.
2. Chroma receives the vectors.
3. Postgres flips the paper to ``ready``.

A failure at step 2 marks the paper ``failed`` and re-raises. Nothing is ever
left claiming ``ready`` without vectors behind it -- the one state that would
silently return empty results for a paper the user can see listed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from core.chunking.chunker import Chunker
from core.db import models
from core.db.unit_of_work import UnitOfWorkFactory
from core.parser.loader import DocumentLoader
from core.retrieval.vector_store.base import VectorStore

__all__ = ["IngestionResult", "IngestionService"]


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """What one ingestion produced."""

    paper_id: uuid.UUID
    checksum: str
    chunk_count: int
    collection_name: str

    deduplicated: bool = False
    """``True`` when the paper was already ingested and nothing was re-done.
    Callers surface this so a user re-uploading a PDF sees "already indexed"
    rather than a silent no-op."""


class IngestionService:
    """Runs a PDF through parse → chunk → embed → store.

    Args:
        loader: Validates and parses the PDF.
        chunker: Splits the parsed document.
        vector_store: Embeds and indexes chunks. Its embedder determines the
            collection namespace recorded against the paper.
        unit_of_work: Opens a Postgres transaction and yields its repositories.
    """

    def __init__(
        self,
        *,
        loader: DocumentLoader,
        chunker: Chunker,
        vector_store: VectorStore,
        unit_of_work: UnitOfWorkFactory,
    ) -> None:
        self._loader = loader
        self._chunker = chunker
        self._vector_store = vector_store
        self._unit_of_work = unit_of_work

    def ingest(self, pdf_path: Path, *, storage_path: str | None = None) -> IngestionResult:
        """Ingest one PDF.

        Args:
            pdf_path: The file to ingest.
            storage_path: Where the original is retained. Defaults to
                ``pdf_path``; the API will pass its own upload location once
                uploads exist.

        Returns:
            An :class:`IngestionResult`. Re-ingesting a paper that is already
            ``ready`` returns immediately with ``deduplicated=True``.

        Raises:
            core.parser.exceptions.DocumentError: If the PDF is unreadable,
                encrypted, oversized, or has no extractable text. Nothing is
                written in that case.
        """
        document = self._loader.load(pdf_path)
        collection_name = self._vector_store.collection_name

        with self._unit_of_work() as uow:
            existing = uow.papers.get_by_checksum(document.checksum)
            if existing is not None and existing.status is models.PaperStatus.READY:
                return IngestionResult(
                    paper_id=existing.id,
                    checksum=existing.checksum,
                    chunk_count=uow.chunks.count_for_paper(existing.id),
                    collection_name=collection_name,
                    deduplicated=True,
                )

        chunks = self._chunker.chunk(document)
        embedder = self._vector_store.embedder

        with self._unit_of_work() as uow:
            paper = uow.papers.get_by_checksum(document.checksum) or uow.papers.create(
                document, storage_path=storage_path or str(pdf_path)
            )
            uow.papers.set_status(paper, models.PaperStatus.PROCESSING)
            uow.chunks.replace_for_paper(paper.id, chunks)
            uow.index_versions.get_or_create(
                collection_name=collection_name,
                embedding_model=embedder.name,
                embedding_model_id=embedder.model_id,
                version=collection_name.rpartition("::")[2],
                dimension=embedder.dimension,
            )
            paper_id = paper.id

        try:
            self._vector_store.add(chunks)
        except Exception:
            self._mark(paper_id, models.PaperStatus.FAILED)
            raise

        self._mark(paper_id, models.PaperStatus.READY)
        return IngestionResult(
            paper_id=paper_id,
            checksum=document.checksum,
            chunk_count=len(chunks),
            collection_name=collection_name,
        )

    def _mark(self, paper_id: uuid.UUID, status: models.PaperStatus) -> None:
        """Set a paper's status in its own short transaction."""
        with self._unit_of_work() as uow:
            paper = uow.papers.get(paper_id)
            if paper is not None:
                uow.papers.set_status(paper, status)
