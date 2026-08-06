"""Polling: what happened to the work an endpoint handed off.

One endpoint for every asynchronous operation in the platform, because there is
one :class:`~core.db.models.Job` entity behind all of them. A client that can
poll an ingest can poll an experiment run without learning a second contract.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from api.dependencies import JobServiceDep
from api.exceptions.handlers import NotFoundError
from api.schemas.jobs import JobResponse

__all__ = ["router"]

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobResponse, summary="Get a job's status")
def get_job(job_id: uuid.UUID, jobs: JobServiceDep) -> JobResponse:
    """Return a job's current state.

    Reads the database rather than the queue: a finished RQ job expires and
    Redis can be flushed, so the durable row is the only thing that can answer
    this after a restart.
    """
    job = jobs.get(job_id)
    if job is None:
        raise NotFoundError(f"No job with id {job_id}.")
    return JobResponse.from_domain(job)
