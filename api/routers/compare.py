"""Paper comparison: a job, for the same reason a literature review is one.

A comparison runs a retrieval agent per named paper -- each of which may search
twice and grade what it found -- and then one synthesis across all of them. That
is tens of seconds on a hosted model and minutes on a local one, so the request
records a job and returns immediately. The comparison arrives on the job's
``result`` envelope, read back through the same ``GET /v1/jobs/{id}`` that
reports an upload or a review.

``system_design_document.md`` §7 lists ``POST /v1/compare`` without the ``202``
annotation its sibling carries. It is job-based here because the operation is
architecturally identical to a review and measurably as slow; §7 has been
updated to match rather than left to disagree with the running service.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from api.dependencies import JobServiceDep
from api.schemas.compare import ComparisonRequest
from api.schemas.jobs import JobResponse
from core.agents.compare import MIN_PAPERS
from core.db import models
from core.tasks import COMPARE_TASK, compare_detail

__all__ = ["router"]

router = APIRouter(tags=["compare"])


@router.post(
    "/compare",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
    summary="Compare several indexed papers side by side",
)
def request_comparison(request: ComparisonRequest, jobs: JobServiceDep) -> JobResponse:
    """Queue a paper comparison and return the job to poll.

    Returns:
        The queued job. Poll ``GET /v1/jobs/{id}``; on success its ``result``
        carries the comparison — an overview, methods, results and conclusions
        per paper, agreements, disagreements, and citations that resolve to
        specific passages.

    Raises:
        ValueError: If the focus is whitespace-only, or deduplication leaves
            fewer than two papers. Both are checked here as well as in the crew
            because the schema's own constraints accept them: ``max_length``
            accepts spaces and ``min_length`` counts a repeated id twice, and
            either would otherwise cost a full comparison run before failing.
    """
    if request.has_blank_focus:
        raise ValueError("Cannot compare on an empty focus.")
    if request.has_too_few_distinct_papers:
        raise ValueError(f"A comparison needs at least {MIN_PAPERS} distinct papers.")

    paper_ids = [str(identifier) for identifier in request.distinct_paper_ids]
    job = jobs.enqueue(
        models.JobType.COMPARISON,
        COMPARE_TASK,
        paper_ids,
        request.focus,
        detail=compare_detail(paper_ids, request.focus),
    )
    return JobResponse.from_domain(job)
