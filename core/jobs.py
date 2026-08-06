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
from dataclasses import dataclass
from datetime import datetime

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
    "JobRecord",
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

    def mark_succeeded(self, job_id: uuid.UUID, *, result_ref: str | None = None) -> None:
        """Record success, and what the job produced."""
        with session_scope(self._session_factory) as session:
            JobRepository(session).mark_succeeded(job_id, result_ref=result_ref)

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
    )
