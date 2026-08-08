"""Data access for papers, chunks, index versions, and background jobs.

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
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from core.chunking.chunk import Chunk
from core.db import models
from core.parser.document import Document

__all__ = [
    "ChunkRepository",
    "ExperimentRepository",
    "IndexVersionRepository",
    "JobRepository",
    "PaperRepository",
]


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

    def list(self, *, limit: int = 20, offset: int = 0) -> list[models.Paper]:
        """Return a page of papers, newest first.

        Newest first because the list is a working view of a corpus being built
        up, and the paper someone just uploaded is the one they are looking for.
        Ordered by ``created_at`` *and* ``id`` so the ordering is total: two
        papers ingested in the same batch can share a timestamp, and a
        non-deterministic tiebreak would let a row appear on two pages or on
        neither.
        """
        return list(
            self._session.scalars(
                select(models.Paper)
                .order_by(models.Paper.created_at.desc(), models.Paper.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )

    def count(self) -> int:
        """Return how many papers exist, for a paginated response's total."""
        return self._session.scalar(select(func.count()).select_from(models.Paper)) or 0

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
            venue=metadata.venue,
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

    def update_metadata(self, paper: models.Paper, document: Document) -> None:
        """Overwrite a paper's bibliographic fields from a freshly parsed document.

        The checksum and storage path are untouched -- this is the same file,
        re-parsed. Used by a reindex refresh (:mod:`core.reindex`): the bytes
        on disk have not changed, but a parser fix can extract a different
        title, year, or author list from them the next time it runs.
        """
        metadata = document.metadata
        paper.title = metadata.title
        paper.abstract = metadata.abstract
        paper.doi = metadata.doi
        paper.year = metadata.year
        paper.venue = metadata.venue
        paper.authors = list(metadata.authors)
        paper.keywords = list(metadata.keywords)
        paper.page_count = document.page_count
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

    def list_for_paper(
        self,
        paper_id: uuid.UUID,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[models.Chunk]:
        """Return a paper's chunks in reading order.

        Args:
            paper_id: Owning paper.
            limit: Maximum chunks to return. ``None`` returns all of them, which
                is what the ingestion path wants; the API always passes a page
                size, because a 200-page paper is thousands of chunks.
            offset: Chunks to skip.
        """
        statement = (
            select(models.Chunk)
            .where(models.Chunk.paper_id == paper_id)
            .order_by(models.Chunk.chunk_index)
            .offset(offset)
        )
        if limit is not None:
            statement = statement.limit(limit)
        return list(self._session.scalars(statement))

    def count_for_paper(self, paper_id: uuid.UUID) -> int:
        """Return how many chunks a paper has stored."""
        return (
            self._session.scalar(
                select(func.count())
                .select_from(models.Chunk)
                .where(models.Chunk.paper_id == paper_id)
            )
            or 0
        )

    def list_corpus(self) -> list[Chunk]:
        """Return every indexed chunk as a domain object, for an in-memory index.

        Joins ``paper`` because a domain :class:`~core.chunking.chunk.Chunk`
        carries ``document_checksum`` and the chunk row carries only
        ``paper_id`` -- the checksum is what a retrieval filter and a citation
        both speak.

        **Only ``ready`` papers.** A paper mid-ingest has chunk rows but not yet
        its vectors, so including it here would put text in the lexical index
        that dense retrieval cannot see -- and a hybrid query fusing the two
        would rank a passage that only one half of it can find.

        Ordered by paper then position so the corpus is deterministic: BM25
        scores do not depend on order, but reproducible experiments do.
        """
        rows = self._session.execute(
            select(models.Chunk, models.Paper.checksum)
            .join(models.Paper, models.Chunk.paper_id == models.Paper.id)
            .where(models.Paper.status == models.PaperStatus.READY)
            .order_by(models.Paper.id, models.Chunk.chunk_index)
        )
        return [
            Chunk(
                id=row.Chunk.id,
                document_checksum=row.checksum,
                index=row.Chunk.chunk_index,
                text=row.Chunk.text,
                page_number=row.Chunk.page_number,
                section=row.Chunk.section,
                section_title=row.Chunk.section_title,
            )
            for row in rows
        ]

    def list_domain_for_paper(self, paper_id: uuid.UUID, *, document_checksum: str) -> list[Chunk]:
        """Return one paper's chunks as domain objects, in reading order.

        Args:
            paper_id: Owning paper.
            document_checksum: The paper's checksum. A domain
                :class:`~core.chunking.chunk.Chunk` carries it and the chunk
                row does not; passed in rather than joined for it, since a
                caller reindexing one paper already has the row this is
                scoped to.

        For embedding a paper's existing chunks into a different model's
        collection (:func:`core.reindex.switch_embedding_model`) -- the same
        row-to-domain conversion :meth:`list_corpus` does, scoped to one
        paper instead of the whole ready corpus.
        """
        rows = self._session.scalars(
            select(models.Chunk)
            .where(models.Chunk.paper_id == paper_id)
            .order_by(models.Chunk.chunk_index)
        )
        return [
            Chunk(
                id=row.id,
                document_checksum=document_checksum,
                index=row.chunk_index,
                text=row.text,
                page_number=row.page_number,
                section=row.section,
                section_title=row.section_title,
            )
            for row in rows
        ]

    def corpus_fingerprint(self) -> tuple[int, str]:
        """Cheaply describe the corpus, so a cached index can tell it has changed.

        Returns:
            ``(chunk count, latest paper update)`` over ``ready`` papers only --
            matching :meth:`list_corpus` exactly, or the fingerprint would say
            "unchanged" about a corpus that is not.

        Two aggregates in one query, because this runs on the read path and its
        whole justification is being much cheaper than the reload it guards.
        A paper appearing, disappearing, or being re-ingested moves one or both
        values; ``updated_at`` is what catches a re-ingest that happens to
        produce the same number of chunks.
        """
        count, latest = self._session.execute(
            select(func.count(models.Chunk.id), func.max(models.Paper.updated_at))
            .select_from(models.Chunk)
            .join(models.Paper, models.Chunk.paper_id == models.Paper.id)
            .where(models.Paper.status == models.PaperStatus.READY)
        ).one()
        return int(count or 0), str(latest)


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


class JobRepository:
    """Reads and writes ``job`` rows.

    Deliberately outside :class:`~core.db.unit_of_work.UnitOfWork`. That type
    bundles the repositories that must *commit together*, and a job never does:
    it is written when work is enqueued, and updated by a worker in a different
    process after that work has already committed. Putting it in the unit of
    work would suggest a transaction boundary that does not exist.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, job_id: uuid.UUID) -> models.Job | None:
        """Return a job by id, or ``None``."""
        return self._session.get(models.Job, job_id)

    def create(
        self, job_type: models.JobType, *, detail: dict[str, str] | None = None
    ) -> models.Job:
        """Insert a queued job.

        Written *before* the work is enqueued, so a client always has an id to
        poll. The reverse order has a window in which a worker could start --
        and finish -- a job with no row to record it against.
        """
        job = models.Job(
            type=job_type,
            status=models.JobStatus.QUEUED,
            detail=dict(detail or {}),
        )
        self._session.add(job)
        self._session.flush()
        return job

    def mark_running(self, job_id: uuid.UUID) -> models.Job | None:
        """Move a job to ``running``. Returns ``None`` if the id is unknown."""
        return self._transition(job_id, models.JobStatus.RUNNING)

    def mark_succeeded(
        self,
        job_id: uuid.UUID,
        *,
        result_ref: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> models.Job | None:
        """Move a job to ``succeeded``, recording what it produced.

        ``result_ref`` points at an entity that has its own home; ``result``
        holds a document that has none. They are alternatives.
        """
        return self._transition(
            job_id, models.JobStatus.SUCCEEDED, result_ref=result_ref, result=result
        )

    def mark_failed(self, job_id: uuid.UUID, *, error: str) -> models.Job | None:
        """Move a job to ``failed``, recording why."""
        return self._transition(job_id, models.JobStatus.FAILED, error=error)

    def _transition(
        self,
        job_id: uuid.UUID,
        status: models.JobStatus,
        *,
        result_ref: str | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> models.Job | None:
        """Apply a status change, stamping ``completed_at`` on terminal ones."""
        job = self.get(job_id)
        if job is None:
            return None
        job.status = status
        if result_ref is not None:
            job.result_ref = result_ref
        if result is not None:
            job.result = result
        if error is not None:
            job.error = error
        if status in (models.JobStatus.SUCCEEDED, models.JobStatus.FAILED):
            job.completed_at = datetime.now(UTC)
        self._session.flush()
        return job


class ExperimentRepository:
    """Reads and writes ``experiment`` and ``evaluation`` rows.

    One repository for both, not two: the two tables are always created
    together in a single run (see :mod:`core.evaluation.experiment`) and never
    independently, so splitting them would only add a second constructor call
    every caller has to make in lockstep with the first.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(self, *, pipeline_config: dict[str, Any], dataset_ref: str) -> models.Experiment:
        """Insert an experiment, before it has been scored.

        Args:
            pipeline_config: Recorded verbatim -- see
                :class:`~core.db.models.Experiment` on why this is inline
                JSONB rather than a foreign key.
            dataset_ref: Path to the benchmark file scored against.
        """
        experiment = models.Experiment(pipeline_config=pipeline_config, dataset_ref=dataset_ref)
        self._session.add(experiment)
        self._session.flush()
        return experiment

    def get(self, experiment_id: uuid.UUID) -> models.Experiment | None:
        """Return an experiment by id, or ``None``."""
        return self._session.get(models.Experiment, experiment_id)

    def list(self, *, limit: int = 20, offset: int = 0) -> list[models.Experiment]:
        """Return a page of experiments, newest first. See ``PaperRepository.list``
        on why the ordering includes ``id`` as a tiebreak."""
        return list(
            self._session.scalars(
                select(models.Experiment)
                .order_by(models.Experiment.created_at.desc(), models.Experiment.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )

    def count(self) -> int:
        """Return how many experiments exist, for a paginated response's total."""
        return self._session.scalar(select(func.count()).select_from(models.Experiment)) or 0

    def record_evaluation(
        self, experiment_id: uuid.UUID, *, metrics: dict[str, Any]
    ) -> models.Evaluation:
        """Score an experiment. One call per experiment -- see
        :class:`~core.db.models.Evaluation` on why ``experiment_id`` is unique."""
        evaluation = models.Evaluation(experiment_id=experiment_id, metrics=metrics)
        self._session.add(evaluation)
        self._session.flush()
        return evaluation

    def get_evaluation(self, experiment_id: uuid.UUID) -> models.Evaluation | None:
        """Return the evaluation for an experiment, or ``None`` if not yet scored."""
        return self._session.scalar(
            select(models.Evaluation).where(models.Evaluation.experiment_id == experiment_id)
        )
