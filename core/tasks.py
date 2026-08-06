"""The functions an RQ worker actually runs.

Module-level functions with plain arguments, because that is what RQ can
reference by dotted path and re-import in another process. Every one of them
takes its job id first and is responsible for moving that job through
``running`` → ``succeeded`` / ``failed``: the worker is the only process that
knows how the work went, so it is the only one that can say.

**Each task builds its own services from settings.** The worker is a separate
process with no request context, and rebuilding is what lets it be started
independently of the API and scaled separately from it. It costs a few
milliseconds of wiring per job against work measured in seconds.

**A failed task records the failure and then re-raises.** The record is for the
caller polling ``GET /v1/jobs/{id}``; the re-raise is for RQ, which needs the
exception to move the job to its own failed registry rather than believing the
work succeeded. Swallowing it would make a failure invisible to the queue's own
monitoring.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from core.db import models
from core.db.session import build_engine, build_session_factory
from core.jobs import JobService, build_queue
from core.services import AppSettings, build_ingestion_service

__all__ = ["INGEST_TASK", "build_job_service", "ingest_paper"]

INGEST_TASK = "core.tasks.ingest_paper"
"""Dotted path the API enqueues. Named here rather than written as a literal at
the call site so the path and the function cannot drift apart silently -- a
typo would otherwise surface only when a worker failed to import it."""


def build_job_service(settings: AppSettings | None = None) -> JobService:
    """Assemble a :class:`~core.jobs.JobService` from the environment.

    Shared by the API process (which enqueues) and the worker process (which
    reports), so both talk to the same queue and the same rows.
    """
    _ = settings  # Reserved: job storage follows DATABASE_URL, not AppSettings.
    return JobService(build_session_factory(build_engine()), build_queue())


def ingest_paper(job_id: str, pdf_path: str, storage_path: str | None = None) -> str:
    """Run one PDF through the full ingestion path, reporting on the job.

    Args:
        job_id: The job row to update, as a string -- RQ serializes arguments,
            and a UUID round-trips more reliably as text.
        pdf_path: The uploaded file to ingest.
        storage_path: Where the original is retained. ``None`` uses
            ``pdf_path``.

    Returns:
        The paper id, as a string. RQ keeps this as the job's return value; the
        durable copy is the ``result_ref`` written below.

    Raises:
        Exception: Whatever ingestion raised, after recording it. See the module
            docstring for why it is not swallowed.
    """
    identifier = uuid.UUID(job_id)
    jobs = build_job_service()
    jobs.mark_running(identifier)
    try:
        settings = AppSettings()
        settings.ensure_directories()
        result = build_ingestion_service(settings).ingest(Path(pdf_path), storage_path=storage_path)
    except Exception as error:
        jobs.mark_failed(identifier, error=f"{type(error).__name__}: {error}")
        raise
    jobs.mark_succeeded(identifier, result_ref=str(result.paper_id))
    return str(result.paper_id)


def ingest_detail(filename: str, checksum: str) -> dict[str, str]:
    """The ``detail`` an ingest job carries, so a caller polling knows what it is.

    Kept here beside the task rather than in the API router because it is part
    of the job's contract: whoever changes what the task does is who should
    change what it says about itself.
    """
    return {"kind": models.JobType.INGEST.value, "filename": filename, "checksum": checksum}
