"""Asynchronous work: one generic job record, one queue, one polling contract.

Ingestion, reindexing, experiment runs, literature reviews and evaluation runs
are all long-running, and all of them are *the same problem*: accept the
request, return an id, do the work elsewhere, let the caller poll. So there is
one :class:`~core.db.models.Job` entity rather than a per-feature mechanism, and
one ``GET /v1/jobs/{id}`` rather than a status endpoint per feature.

**Postgres is the record; Redis carries the work.** The row is written before
anything is enqueued and outlives the queue entry, because Redis is a cache that
can be flushed and a finished RQ job expires. A client polling after a restart
must still be told what happened, and it can only be told by something durable.
That ordering also closes a real window: enqueue-then-write lets a fast worker
start, and finish, a job that has no row to record it against.

**The service does not run the work, and the worker does not shape the API.**
:class:`JobService` writes rows and hands RQ a function path;
:mod:`core.tasks` holds the functions the worker imports. Keeping them apart is
what lets the API process enqueue without importing an ingestion stack it will
never execute.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from redis import Redis
from rq import Queue
from sqlalchemy.orm import Session, sessionmaker

from core.db import models
from core.db.repositories import JobRepository
from core.db.session import session_scope

__all__ = [
    "DEFAULT_JOB_TIMEOUT",
    "JOB_RESULT_SCHEMA_VERSION",
    "JobRecord",
    "JobResult",
    "JobService",
    "QueueSettings",
    "build_queue",
]

DEFAULT_JOB_TIMEOUT = 1800
"""Seconds a queued job may run before RQ kills it.

Thirty minutes: ingesting a long paper on CPU means embedding a few thousand
chunks, and the first run also downloads model weights. Short enough that a
wedged job is reclaimed the same afternoon rather than holding a worker
forever.
"""


class QueueSettings(BaseSettings):
    """Where the job queue lives, read from the environment.

    A process edge, so Pydantic validates it
    (``docs/adr/0007-pydantic-at-the-edges.md``). The default points at a local
    Redis on its standard port, so a developer running the Docker Compose stack
    needs no environment at all.
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", env_file=".env")

    redis_url: str = Field(
        default="redis://localhost:6379/0",
        description="Redis connection URL backing the RQ queue.",
    )
    queue_name: str = Field(
        default="research-rag",
        description="RQ queue name. Named rather than 'default' so a shared "
        "Redis does not hand this project's jobs to someone else's worker.",
    )


JOB_RESULT_SCHEMA_VERSION = 1
"""Version of the envelope below.

Bumped when the envelope's *own* shape changes -- not when a payload does. A
reader that finds a version it does not know can say so instead of
misinterpreting the contents, which is the entire reason a stored document
carries its version rather than relying on the code that happens to be deployed.
"""


@dataclass(frozen=True, slots=True)
class JobResult:
    """A document-shaped job output, stored so it can be read on its own.

    Some jobs produce an entity that already has a home -- an ingest produces a
    paper, and :attr:`JobRecord.result_ref` points at it. Others produce a
    *document*: a literature review, a paper comparison, an evaluation report, a
    benchmark summary. Nothing references those, so a table each would be a
    migration per feature for rows only the producing job ever reads.

    They share one envelope instead, and it is deliberately self-describing:
    ``type`` says what the payload is, ``schema_version`` says how to read the
    envelope, and ``metadata`` carries provenance flat enough to compare across
    runs. A document that identifies itself survives the code that wrote it,
    which is what makes storing it in a generic column safe rather than lazy.
    """

    type: str
    """What the payload is, e.g. ``literature_review``. Matches the
    :class:`~core.db.models.JobType` that produced it, so the vocabulary is not
    duplicated."""

    payload: dict[str, Any]
    """The document itself. Nested, unlike this project's other JSONB columns --
    it is a document rather than a set of labels."""

    metadata: dict[str, str] = field(default_factory=dict)
    """Provenance -- prompt identity, model, counts. Flat strings, so it stays
    comparable across runs and hashable into an evaluation config."""

    schema_version: int = JOB_RESULT_SCHEMA_VERSION

    def to_json(self) -> dict[str, Any]:
        """Render for the JSONB column."""
        return {
            "schema_version": self.schema_version,
            "type": self.type,
            "payload": self.payload,
            "metadata": self.metadata,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> JobResult:
        """Read one back.

        Tolerant of a missing ``schema_version`` (treated as 1) because rows
        written before the field existed are still readable, and deliberately
        *not* tolerant of a newer one -- a reader that cannot know what changed
        should say so rather than guess.

        Raises:
            ValueError: If the envelope is from a future version.
        """
        version = int(raw.get("schema_version", 1))
        if version > JOB_RESULT_SCHEMA_VERSION:
            raise ValueError(
                f"Job result uses envelope version {version}, but this build understands "
                f"at most {JOB_RESULT_SCHEMA_VERSION}."
            )
        return cls(
            type=str(raw.get("type", "")),
            payload=dict(raw.get("payload") or {}),
            metadata={str(k): str(v) for k, v in (raw.get("metadata") or {}).items()},
            schema_version=version,
        )


@dataclass(frozen=True, slots=True)
class JobRecord:
    """A job as a caller sees it, detached from the session that read it."""

    id: uuid.UUID
    type: models.JobType
    status: models.JobStatus
    result_ref: str | None
    error: str | None
    detail: dict[str, str]
    created_at: datetime | None
    completed_at: datetime | None
    result: JobResult | None = None
    """The document the job produced, when it produced one."""

    @property
    def is_finished(self) -> bool:
        """Whether polling again could still change anything."""
        return self.status in (models.JobStatus.SUCCEEDED, models.JobStatus.FAILED)


def build_queue(settings: QueueSettings | None = None) -> Queue:
    """Connect to Redis and return the project's queue.

    Args:
        settings: ``None`` reads :class:`QueueSettings` from the environment.

    Returns:
        An RQ queue. Connecting is lazy -- ``Redis.from_url`` does not dial --
        so building one costs nothing and an unreachable Redis surfaces on the
        first enqueue or on ``/v1/ready``, where it can be reported properly.
    """
    resolved = settings or QueueSettings()
    return Queue(resolved.queue_name, connection=Redis.from_url(resolved.redis_url))


class JobService:
    """Creates job records, enqueues the work, and reports on it.

    Args:
        session_factory: From
            :func:`core.db.session.build_session_factory`.
        queue: From :func:`build_queue`. The service never executes anything
            itself.
    """

    def __init__(self, session_factory: sessionmaker[Session], queue: Queue) -> None:
        self._session_factory = session_factory
        self._queue = queue

    def enqueue(
        self,
        job_type: models.JobType,
        function_path: str,
        *args: object,
        detail: dict[str, str] | None = None,
        timeout: int = DEFAULT_JOB_TIMEOUT,
    ) -> JobRecord:
        """Record a job and hand the work to a worker.

        Args:
            job_type: Which kind of work this is.
            function_path: Dotted path to the function the worker will call,
                e.g. ``core.tasks.ingest_paper``. A path rather than the
                function object so the API process never imports the ingestion
                stack it does not run.
            *args: Positional arguments for that function, after the job id --
                every task takes its own id first so it can report its progress.
            detail: What the job was asked to do, for a caller reading its
                status later.
            timeout: Seconds before RQ kills the job.

        Returns:
            The queued :class:`JobRecord`, with the id a caller polls.
        """
        with session_scope(self._session_factory) as session:
            job = JobRepository(session).create(job_type, detail=detail)
            record = _to_record(job)
        # Enqueued after the row is committed, never before: a worker fast
        # enough to finish between the two would have nothing to update.
        self._queue.enqueue(function_path, str(record.id), *args, job_timeout=timeout)
        return record

    def get(self, job_id: uuid.UUID) -> JobRecord | None:
        """Return a job's current state, or ``None`` if the id is unknown."""
        with session_scope(self._session_factory) as session:
            job = JobRepository(session).get(job_id)
            return None if job is None else _to_record(job)

    def mark_running(self, job_id: uuid.UUID) -> None:
        """Record that a worker has picked the job up."""
        with session_scope(self._session_factory) as session:
            JobRepository(session).mark_running(job_id)

    def mark_succeeded(
        self,
        job_id: uuid.UUID,
        *,
        result_ref: str | None = None,
        result: JobResult | None = None,
    ) -> None:
        """Record success, and what the job produced.

        Args:
            job_id: The job to close.
            result_ref: Identifier of an entity the job produced, when it
                produced one with a home of its own.
            result: The document the job produced, when it produced one with no
                home of its own. The two are alternatives, not a pair.
        """
        with session_scope(self._session_factory) as session:
            JobRepository(session).mark_succeeded(
                job_id, result_ref=result_ref, result=result.to_json() if result else None
            )

    def mark_failed(self, job_id: uuid.UUID, *, error: str) -> None:
        """Record failure, and why -- in words a caller can act on."""
        with session_scope(self._session_factory) as session:
            JobRepository(session).mark_failed(job_id, error=error)


def _to_record(job: models.Job) -> JobRecord:
    """Copy a ``job`` row into a frozen dataclass, inside its session."""
    return JobRecord(
        id=job.id,
        type=job.type,
        status=job.status,
        result_ref=job.result_ref,
        error=job.error,
        detail=dict(job.detail),
        created_at=job.created_at,
        completed_at=job.completed_at,
        result=JobResult.from_json(job.result) if job.result else None,
    )
