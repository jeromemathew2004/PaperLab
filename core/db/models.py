"""SQLAlchemy models for the tables Days 6-7 needs: paper, chunk, index_version.

The schema targets PostgreSQL specifically rather than the intersection of
Postgres and SQLite -- ``JSONB`` for list-valued bibliographic fields,
``TIMESTAMP WITH TIME ZONE`` for every timestamp, native ``UUID`` keys. Unit
tests isolate logic behind the repository interfaces instead of running a
portable schema against SQLite, and the real schema is exercised by the
``integration``-marked tests against a live Postgres (see ``tests/integration/``
and the CI workflow).

Six tables exist now: the three the ingestion path needs, ``Job`` (the API's
asynchronous upload), and ``Experiment``/``Evaluation`` (Days 20-21's
evaluation harness). ``Citation``, ``SearchLog``, ``PipelineConfiguration``,
``Dataset`` and ``PromptTemplate`` are specified in
``system_design_document.md`` §8 and arrive with the features that use them --
``Experiment.pipeline_config``/``dataset_ref`` deliberately do *not* normalise
into ``PipelineConfiguration``/``Dataset`` tables yet (see ``Experiment``'s own
docstring): nothing today queries across experiments by config, and building
that normalisation speculatively is exactly what ``core.evaluation``'s modules
have already been avoiding.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from core.parser.document import SectionKind

__all__ = [
    "Base",
    "Chunk",
    "Evaluation",
    "Experiment",
    "IndexVersion",
    "Job",
    "JobStatus",
    "JobType",
    "Paper",
    "PaperStatus",
]

_CHECKSUM_LENGTH = 64
"""SHA-256 hex digest length. Fixed-width, so the column is ``CHAR``-like rather
than unbounded text."""


def _enum_values(enum_class: type[StrEnum]) -> list[str]:
    """Persist an enum by its ``value``, not its member name.

    SQLAlchemy stores enum *names* by default, which would put ``'PROCESSING'``
    and ``'METHODOLOGY'`` in columns that ``system_design_document.md`` §8 and
    every other layer of this project spell in lowercase. Passing this as
    ``values_callable`` keeps the database agreeing with the domain objects.
    """
    return [member.value for member in enum_class]


class Base(DeclarativeBase):
    """Declarative base for every table in this project."""


class PaperStatus(StrEnum):
    """Lifecycle of an uploaded paper (``system_design_document.md`` §8)."""

    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Paper(Base):
    """An uploaded PDF and its best-effort bibliographic metadata.

    Metadata fields are nullable because extraction is heuristic and frequently
    comes up empty (``core.parser.document.PaperMetadata``) -- a paper with no
    detectable DOI is still a valid, searchable paper, so the schema must not
    demand one.
    """

    __tablename__ = "paper"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    checksum: Mapped[str] = mapped_column(String(_CHECKSUM_LENGTH), unique=True, index=True)
    """SHA-256 of the file bytes. Unique because it *is* the dedup rule: the same
    paper re-uploaded under a different filename must collide here."""

    title: Mapped[str | None] = mapped_column(Text)
    abstract: Mapped[str | None] = mapped_column(Text)
    doi: Mapped[str | None] = mapped_column(Text)
    year: Mapped[int | None] = mapped_column(Integer)

    venue: Mapped[str | None] = mapped_column(Text)
    """Where the work was published, as its own front matter states it. Stored
    verbatim rather than normalised to a canonical name -- see
    ``core.parser.document.PaperMetadata.venue``."""

    authors: Mapped[list[str]] = mapped_column(JSONB, default=list)
    """JSONB rather than a join table: authors are read as a whole list, never
    queried individually in v1, and never shared between papers as entities."""

    keywords: Mapped[list[str]] = mapped_column(JSONB, default=list)

    storage_path: Mapped[str] = mapped_column(Text)
    page_count: Mapped[int] = mapped_column(Integer)

    status: Mapped[PaperStatus] = mapped_column(
        # Native PG enum: three stable values, so DB-level enforcement is worth
        # the ALTER TYPE cost on the rare occasion one is added.
        SAEnum(
            PaperStatus,
            name="paper_status",
            values_callable=_enum_values,
        ),
        default=PaperStatus.PROCESSING,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="paper",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Chunk(Base):
    """One retrievable span of a paper, mirroring what is stored in the vector DB.

    The primary key is the *deterministic* chunk id from
    ``core.chunking.chunk.make_chunk_id``, not a surrogate. Chroma stores its
    vectors under the same id, so the two stores reconcile by key alone with no
    mapping table, and re-ingesting an unchanged paper upserts in both.
    """

    __tablename__ = "chunk"
    __table_args__ = (
        UniqueConstraint("paper_id", "chunk_index", name="uq_chunk_paper_index"),
        CheckConstraint("page_number >= 1", name="ck_chunk_page_number_positive"),
        CheckConstraint("chunk_index >= 0", name="ck_chunk_index_non_negative"),
        Index("ix_chunk_paper_id_section", "paper_id", "section"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)

    paper_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("paper.id", ondelete="CASCADE"), index=True
    )

    chunk_index: Mapped[int] = mapped_column(Integer)
    """0-based position in reading order. Named ``chunk_index`` in SQL because
    ``index`` is a keyword there; the domain object calls it ``index``."""

    text: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int] = mapped_column(Integer)

    section: Mapped[SectionKind] = mapped_column(
        # Non-native: rendered as VARCHAR + CHECK. SectionKind is documented as
        # extensible, and adding a value to a native PG enum needs ALTER TYPE in
        # a migration -- friction that buys nothing a CHECK does not. Using a
        # bare String here instead would read back a plain str rather than a
        # SectionKind, silently breaking the round trip.
        SAEnum(
            SectionKind,
            native_enum=False,
            # SQLAlchemy 2.0 defaults this to False, which would leave the
            # column an unconstrained VARCHAR and make the comment above a lie.
            create_constraint=True,
            length=32,
            name="ck_chunk_section",
            values_callable=_enum_values,
        ),
        default=SectionKind.OTHER,
    )
    section_title: Mapped[str] = mapped_column(Text, default="")

    paper: Mapped[Paper] = relationship(back_populates="chunks")


class IndexVersion(Base):
    """A vector-store collection: which embedding model produced it, and when.

    Exists so a collection can always be traced back to the exact checkpoint that
    built it. Switching embedding models creates a new row and a new collection
    rather than mutating this one -- that is what makes reindexing explicit.
    """

    __tablename__ = "index_version"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    collection_name: Mapped[str] = mapped_column(Text, unique=True, index=True)
    """The logical ``{embedding_model}::{version}`` name, matching
    ``VectorStore.collection_name`` -- not the sanitized physical name, which is
    a Chroma implementation detail."""

    embedding_model: Mapped[str] = mapped_column(Text)
    """Registry name, e.g. ``bge-small``."""

    embedding_model_id: Mapped[str] = mapped_column(Text)
    """Fully qualified checkpoint, e.g. ``BAAI/bge-small-en-v1.5``."""

    version: Mapped[str] = mapped_column(Text)
    dimension: Mapped[int] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class JobType(StrEnum):
    """What a background job is doing (``system_design_document.md`` §8).

    Every long-running operation in the platform is one of these. They are
    declared together rather than per-feature because the ``Job`` row is
    deliberately generic: one table, one polling endpoint, one status vocabulary
    for ingestion, reindexing, experiments, literature reviews and evaluation
    runs. A second job mechanism per feature would mean a second polling
    contract per feature.
    """

    INGEST = "ingest"
    REINDEX = "reindex"
    EXPERIMENT = "experiment"
    LITERATURE_REVIEW = "literature_review"
    COMPARISON = "comparison"
    EVALUATE = "evaluate"


class JobStatus(StrEnum):
    """Where a background job has got to."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Job(Base):
    """One unit of asynchronous work, tracked independently of the queue.

    The row is the source of truth, not the RQ job. A queue entry is transient
    -- Redis is a cache that can be flushed, and a finished RQ job expires -- so
    a client polling ``GET /v1/jobs/{id}`` after a restart must still be told
    what happened. Redis carries the *work*; Postgres carries the *record*.

    ``result_ref`` is a reference rather than a payload: an ingest job resolves
    to a paper id, an experiment to an experiment id. Storing the result itself
    would duplicate a row that already exists somewhere better, and would make
    this table grow with data nothing queries it for.
    """

    __tablename__ = "job"
    __table_args__ = (Index("ix_job_type_status", "type", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    type: Mapped[JobType] = mapped_column(
        SAEnum(JobType, name="job_type", values_callable=_enum_values),
        index=True,
    )
    status: Mapped[JobStatus] = mapped_column(
        SAEnum(JobStatus, name="job_status", values_callable=_enum_values),
        default=JobStatus.QUEUED,
        index=True,
    )

    result_ref: Mapped[str | None] = mapped_column(Text)
    """Identifier of an existing entity the job produced -- a paper id for an
    ingest, an experiment id for a run. A *pointer*, for outputs that have a home
    of their own."""

    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """The job's output, for the outputs that have no home of their own.

    A literature review, a paper comparison, an evaluation report and a
    benchmark summary are all documents rather than entities: nothing else
    references them, and giving each a table would mean a migration per feature
    for rows only ever read by the job that produced them.

    Stored as a self-describing envelope -- ``schema_version``, ``type``,
    ``payload``, ``metadata`` (see :class:`~core.jobs.JobResult`) -- so a stored
    document can be read without the code that wrote it, and so a later reader
    can branch on the version rather than guess at the shape.

    Unlike this table's other JSONB columns, the values here are nested rather
    than flat strings: it is a document, not a set of labels. If reviews later
    become first-class entities with their own lifecycle -- sharing, editing,
    history, search -- they can be promoted to a table without changing how jobs
    execute.
    """

    error: Mapped[str | None] = mapped_column(Text)
    """Why it failed, in words a caller can act on. ``None`` while it has not."""

    detail: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    """What the job was asked to do -- the filename uploaded, the config run.
    Flat strings, like every other JSONB column here, so it stays comparable."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Experiment(Base):
    """A pipeline-configuration run, scored against a labelled benchmark.

    ``pipeline_config`` and ``dataset_ref`` are inline rather than
    foreign-keyed to separate ``PipelineConfiguration``/``Dataset`` tables the
    way ``system_design_document.md`` §8 originally specifies. Nothing in this
    codebase queries across experiments by configuration yet -- there is no
    dashboard, ``frontend/`` is still scaffolded -- so normalising for that
    now would be exactly the speculative abstraction ``core.evaluation``'s own
    modules have consistently avoided. Postgres can still filter/group on
    JSONB fields if that need arrives before the normalised tables do; this
    does not foreclose them, it just does not pre-build them unused.
    """

    __tablename__ = "experiment"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    pipeline_config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    """What was run -- e.g. ``{"retriever": "hybrid", "reranker": null}``.
    Recorded verbatim from the request, not normalised, so a run is always
    traceable to its exact configuration even before any table exists to
    query across many."""

    dataset_ref: Mapped[str] = mapped_column(Text)
    """Path to the benchmark JSON file scored against, e.g.
    ``benchmarks/retrieval/v1.json``. A plain path rather than a foreign key
    into a ``Dataset`` table for the same reason as ``pipeline_config`` --
    the dataset already carries its own version
    (:class:`~core.evaluation.benchmark.RetrievalBenchmark.schema_version`)."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    evaluation: Mapped[Evaluation | None] = relationship(
        back_populates="experiment",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Evaluation(Base):
    """The metrics attached to one experiment (1:1, ``system_design_document.md`` §8).

    A separate table from ``Experiment`` rather than a column on it: the two
    are conceptually distinct (what was run, versus how it scored), and
    ``GET /v1/experiments/{id}/evaluation`` is its own route because of that
    distinction, not despite it.
    """

    __tablename__ = "evaluation"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    experiment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment.id", ondelete="CASCADE"), unique=True, index=True
    )
    """``unique=True`` is what makes this 1:1 rather than 1:many -- a second
    evaluation for one experiment is a bug, not a re-run (a re-run is a new
    ``Experiment`` row)."""

    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    """Flat metric name to value, e.g. ``{"recall_at_10": 0.788, "mrr":
    0.886}``. Keys name their own depth (``_at_10``) rather than relying on a
    sibling column, so the blob reads correctly even in isolation from the
    row that produced it. v1 holds only the deterministic retrieval metrics
    from :mod:`core.evaluation.metrics`; a stochastic metric (Faithfulness,
    Answer Relevance) would need ``{"mean": ..., "std": ..., "n": ...}``
    per ``PRD.md`` §9, not a bare float -- deferred with the generation-metrics
    experiment type itself, see :mod:`core.evaluation.experiment`."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    experiment: Mapped[Experiment] = relationship(back_populates="evaluation")
