"""Data access for papers, chunks, and index versions.

Each repository wraps a :class:`~sqlalchemy.orm.Session` and speaks in domain
objects at its boundary -- a :class:`core.parser.document.Document` goes in, a
``Paper`` row comes out. Keeping the translation here is what lets the ingestion
service be unit-tested against a stand-in repository without a database, while
the SQL itself is covered by the ``integration``-marked tests.

Repositories never commit. The caller owns the transaction boundary
(:func:`core.db.session.session_scope`), so writing a paper and its chunks is
one atomic unit rather than two independently-failing ones.

ORM classes are referenced as ``models.Chunk`` rather than imported bare,
because :class:`core.chunking.chunk.Chunk` is a different thing with the same
name and confusing the two would be easy and silent.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.chunking.chunk import Chunk
from core.db import models
from core.parser.document import Document

__all__ = ["ChunkRepository", "IndexVersionRepository", "PaperRepository"]


class PaperRepository:
    """Reads and writes ``paper`` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_checksum(self, checksum: str) -> models.Paper | None:
        """Return the paper with this file checksum, or ``None``.

        This is the deduplication lookup: the same PDF re-uploaded under a
        different filename resolves to the existing row.
        """
        return self._session.scalar(select(models.Paper).where(models.Paper.checksum == checksum))

    def get(self, paper_id: uuid.UUID) -> models.Paper | None:
        """Return a paper by id, or ``None``."""
        return self._session.get(models.Paper, paper_id)

    def create(self, document: Document, *, storage_path: str) -> models.Paper:
        """Insert a paper from a parsed document.

        Bibliographic fields come from best-effort extraction and are stored as
        found, including ``None`` -- guessing a title is worse than admitting
        there isn't one.

        Args:
            document: The parsed, validated source document.
            storage_path: Where the original file was saved.

        Returns:
            The pending ``Paper``, flushed so its generated id is available to
            the caller (chunks need it) but not committed.
        """
        metadata = document.metadata
        paper = models.Paper(
            checksum=document.checksum,
            title=metadata.title,
            abstract=metadata.abstract,
            doi=metadata.doi,
            year=metadata.year,
            authors=list(metadata.authors),
            keywords=list(metadata.keywords),
            storage_path=storage_path,
            page_count=document.page_count,
            status=models.PaperStatus.PROCESSING,
        )
        self._session.add(paper)
        self._session.flush()
        return paper

    def set_status(self, paper: models.Paper, status: models.PaperStatus) -> None:
        """Move a paper through its lifecycle (processing → ready / failed)."""
        paper.status = status
        self._session.flush()

    def delete(self, paper_id: uuid.UUID) -> bool:
        """Delete a paper and, by cascade, its chunks.

        Returns:
            ``True`` if a row was deleted, ``False`` if the id was unknown.
        """
        paper = self.get(paper_id)
        if paper is None:
            return False
        self._session.delete(paper)
        self._session.flush()
        return True


class ChunkRepository:
    """Reads and writes ``chunk`` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def replace_for_paper(self, paper_id: uuid.UUID, chunks: Sequence[Chunk]) -> int:
        """Make this paper's stored chunks exactly ``chunks``.

        Deletes the paper's existing chunks and inserts the new set, rather than
        upserting by id. Re-chunking with different settings can produce *fewer*
        chunks than before, and an upsert would silently leave the surplus
        behind — rows that no longer correspond to anything the vector store
        holds.

        Args:
            paper_id: Owning paper.
            chunks: Domain chunks, in reading order. Empty clears the paper.

        Returns:
            The number of chunks written.
        """
        self._session.execute(delete(models.Chunk).where(models.Chunk.paper_id == paper_id))
        self._session.add_all(
            [
                models.Chunk(
                    id=chunk.id,
                    paper_id=paper_id,
                    chunk_index=chunk.index,
                    text=chunk.text,
                    page_number=chunk.page_number,
                    section=chunk.section,
                    section_title=chunk.section_title,
                )
                for chunk in chunks
            ]
        )
        self._session.flush()
        return len(chunks)

    def list_for_paper(self, paper_id: uuid.UUID) -> list[models.Chunk]:
        """Return a paper's chunks in reading order."""
        return list(
            self._session.scalars(
                select(models.Chunk)
                .where(models.Chunk.paper_id == paper_id)
                .order_by(models.Chunk.chunk_index)
            )
        )

    def count_for_paper(self, paper_id: uuid.UUID) -> int:
        """Return how many chunks a paper has stored."""
        return len(self.list_for_paper(paper_id))


class IndexVersionRepository:
    """Reads and writes ``index_version`` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_collection_name(self, collection_name: str) -> models.IndexVersion | None:
        """Return the index version for a logical collection name, or ``None``."""
        return self._session.scalar(
            select(models.IndexVersion).where(
                models.IndexVersion.collection_name == collection_name
            )
        )

    def get_or_create(
        self,
        *,
        collection_name: str,
        embedding_model: str,
        embedding_model_id: str,
        version: str,
        dimension: int,
    ) -> models.IndexVersion:
        """Return the existing row for ``collection_name``, or insert one.

        Idempotent by design: every ingestion records which index it wrote to,
        and the first paper into a collection is the one that creates the row.
        """
        existing = self.get_by_collection_name(collection_name)
        if existing is not None:
            return existing
        index_version = models.IndexVersion(
            collection_name=collection_name,
            embedding_model=embedding_model,
            embedding_model_id=embedding_model_id,
            version=version,
            dimension=dimension,
        )
        self._session.add(index_version)
        self._session.flush()
        return index_version
