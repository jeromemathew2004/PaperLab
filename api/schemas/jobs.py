"""The polling contract every asynchronous operation shares."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from core.db import models
from core.jobs import JobRecord

__all__ = ["JobResponse"]


class JobResponse(BaseModel):
    """A job's current state.

    One shape for ingestion, reindexing, experiments, literature reviews and
    evaluation runs, so a client writes one polling loop rather than five.
    """

    id: uuid.UUID
    type: models.JobType
    status: models.JobStatus
    result_ref: str | None = Field(
        default=None,
        description="Identifier of what the job produced -- a paper id for an ingest, an "
        "experiment id for a run. Present only once succeeded.",
    )
    error: str | None = Field(
        default=None, description="Why it failed, in words a caller can act on."
    )
    detail: dict[str, str] = Field(
        default_factory=dict, description="What the job was asked to do."
    )
    created_at: datetime | None = None
    completed_at: datetime | None = None

    @classmethod
    def from_domain(cls, job: JobRecord) -> JobResponse:
        """Build from a :class:`~core.jobs.JobRecord`."""
        return cls(
            id=job.id,
            type=job.type,
            status=job.status,
            result_ref=job.result_ref,
            error=job.error,
            detail=job.detail,
            created_at=job.created_at,
            completed_at=job.completed_at,
        )
