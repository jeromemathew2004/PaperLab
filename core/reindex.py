"""Refreshing or migrating an already-indexed paper, without a re-upload.

Two operations share this module because both start from "a paper that is
already ``ready``" and both write to a vector store, but their risk profiles
differ enough to warrant separate functions rather than one with a branch:

**refresh_paper() re-parses the paper's stored PDF.** It exists because
extraction is heuristic (``core/parser/metadata.py``) and a bug fix changes
what the *same* PDF yields the next time it is parsed -- the state two papers
ingested before such a fix are stuck in until this exists. It rewrites
``Paper``'s bibliographic fields, replaces its chunks, and re-embeds them
under the vector store it is given (normally whatever
:class:`~core.services.AppSettings` currently configures), going through the
same processing → ready/failed state :mod:`core.ingestion` uses -- Postgres
and Chroma cannot share a transaction, so that state is what a partial
failure leaves behind instead of a paper silently claiming vectors it does
not have.

**switch_embedding_model() does not re-parse anything.** It takes the chunks
already in Postgres and embeds them into a *different* model's collection --
the operation ``system_design_document.md`` §7 specifies for this endpoint.
The paper's existing collection and status are untouched throughout: nothing
about what is currently searchable changes, so there is no failure window to
protect and no reason to mark the paper anything but ``ready`` for the
duration.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from core.chunking.chunker import Chunker
from core.db import models
from core.db.unit_of_work import UnitOfWork, UnitOfWorkFactory
from core.parser.loader import DocumentLoader
from core.retrieval.vector_store.base import VectorStore

__all__ = ["PaperNotFoundError", "ReindexResult", "refresh_paper", "switch_embedding_model"]


class PaperNotFoundError(Exception):
    """No paper exists with the given id."""


@dataclass(frozen=True, slots=True)
class ReindexResult:
    """What one reindex operation produced."""

    paper_id: uuid.UUID
    checksum: str
    chunk_count: int
    collection_name: str


def refresh_paper(
    paper_id: uuid.UUID,
    *,
    loader: DocumentLoader,
    chunker: Chunker,
    vector_store: VectorStore,
    unit_of_work: UnitOfWorkFactory,
) -> ReindexResult:
    """Re-parse a paper's stored PDF and rebuild its metadata, chunks and vectors.

    Args:
        paper_id: The paper to refresh. Must already exist.
        loader: Re-parses the file at the paper's stored path.
        chunker: Re-splits the freshly parsed document.
        vector_store: Where the new chunks are embedded and stored.
        unit_of_work: Opens the transactions this reads and writes through.

    Returns:
        A :class:`ReindexResult` describing what was written.

    Raises:
        PaperNotFoundError: If no paper exists with this id.
        core.parser.exceptions.DocumentError: If the stored file can no
            longer be parsed. The paper is marked ``failed``; nothing is left
            claiming ``ready`` without vectors behind it, the same invariant
            :meth:`~core.ingestion.IngestionService.ingest` protects.
    """
    with unit_of_work() as uow:
        paper = uow.papers.get(paper_id)
        if paper is None:
            raise PaperNotFoundError(f"No paper with id {paper_id}.")
        storage_path = paper.storage_path
        checksum = paper.checksum

    document = loader.load(Path(storage_path))
    chunks = chunker.chunk(document)
    collection_name = vector_store.collection_name

    with unit_of_work() as uow:
        paper = uow.papers.get(paper_id)
        if paper is None:
            raise PaperNotFoundError(f"No paper with id {paper_id}.")
        uow.papers.set_status(paper, models.PaperStatus.PROCESSING)
        uow.papers.update_metadata(paper, document)
        uow.chunks.replace_for_paper(paper.id, chunks)
        _register_index_version(uow, vector_store)

    try:
        # Delete before add: re-parsing can yield fewer chunks than before
        # (a shorter chunker, a text-extraction fix), and an upsert-only add
        # would leave the surplus behind as vectors with no chunk row to
        # match -- ingest() never has to handle this, since a fresh upload
        # starts from nothing.
        vector_store.delete_document(checksum)
        vector_store.add(chunks)
    except Exception:
        _mark(unit_of_work, paper_id, models.PaperStatus.FAILED)
        raise

    _mark(unit_of_work, paper_id, models.PaperStatus.READY)
    return ReindexResult(
        paper_id=paper_id,
        checksum=checksum,
        chunk_count=len(chunks),
        collection_name=collection_name,
    )


def switch_embedding_model(
    paper_id: uuid.UUID,
    *,
    vector_store: VectorStore,
    unit_of_work: UnitOfWorkFactory,
) -> ReindexResult:
    """Embed a paper's existing chunks into ``vector_store``'s collection.

    Args:
        paper_id: The paper to migrate. Must already exist.
        vector_store: The *target* collection, built from a different
            embedding model than the paper currently uses. Its own current
            collection is untouched by this call.
        unit_of_work: Opens the transactions this reads and writes through.

    Returns:
        A :class:`ReindexResult` describing what was written.

    Raises:
        PaperNotFoundError: If no paper exists with this id.
    """
    with unit_of_work() as uow:
        paper = uow.papers.get(paper_id)
        if paper is None:
            raise PaperNotFoundError(f"No paper with id {paper_id}.")
        chunks = uow.chunks.list_domain_for_paper(paper.id, document_checksum=paper.checksum)
        checksum = paper.checksum
        collection_name = vector_store.collection_name
        _register_index_version(uow, vector_store)

    vector_store.add(chunks)
    return ReindexResult(
        paper_id=paper_id,
        checksum=checksum,
        chunk_count=len(chunks),
        collection_name=collection_name,
    )


def _register_index_version(uow: UnitOfWork, vector_store: VectorStore) -> None:
    """Record ``vector_store``'s collection, if this is the first write to it."""
    embedder = vector_store.embedder
    collection_name = vector_store.collection_name
    uow.index_versions.get_or_create(
        collection_name=collection_name,
        embedding_model=embedder.name,
        embedding_model_id=embedder.model_id,
        version=collection_name.rpartition("::")[2],
        dimension=embedder.dimension,
    )


def _mark(unit_of_work: UnitOfWorkFactory, paper_id: uuid.UUID, status: models.PaperStatus) -> None:
    """Set a paper's status in its own short transaction."""
    with unit_of_work() as uow:
        paper = uow.papers.get(paper_id)
        if paper is not None:
            uow.papers.set_status(paper, status)
