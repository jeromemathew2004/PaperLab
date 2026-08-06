"""Literature review: a job, because it is the longest thing the platform does.

One review runs a retrieval agent per paper — each of which may search twice and
grade what it found — and then one synthesis over all of their passages. On a
local model that is minutes, not seconds, so the request records a job and
returns immediately. The review arrives on the job's ``result`` envelope
(:class:`~core.jobs.JobResult`), read back through the same
``GET /v1/jobs/{id}`` that reports an upload.

That reuse is the point of a generic job entity: a client that can poll an
ingest can poll a review without learning a second contract.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from api.dependencies import JobServiceDep
from api.schemas.jobs import JobResponse
from api.schemas.review import LiteratureReviewRequest
from core.db import models
from core.tasks import REVIEW_TASK, review_detail

__all__ = ["router"]

router = APIRouter(tags=["literature-review"])


@router.post(
    "/literature-review",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
    summary="Generate a literature review across the indexed papers",
)
def request_review(request: LiteratureReviewRequest, jobs: JobServiceDep) -> JobResponse:
    """Queue a literature review and return the job to poll.

    Returns:
        The queued job. Poll ``GET /v1/jobs/{id}``; on success its ``result``
        carries the review — summary, common findings, contradictions,
        methodology comparison and citations that resolve to specific passages.

    Raises:
        ValueError: If the topic is whitespace-only. Checked here as well as in
            the crew because ``min_length`` on the schema accepts spaces, and a
            blank topic would otherwise cost a full review run before failing.
    """
    if request.is_empty_topic:
        raise ValueError("Cannot review an empty topic.")

    job = jobs.enqueue(
        models.JobType.LITERATURE_REVIEW,
        REVIEW_TASK,
        request.topic,
        request.max_papers,
        detail=review_detail(request.topic, request.max_papers),
    )
    return JobResponse.from_domain(job)
