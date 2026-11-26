"""Running pipeline-configuration experiments and reading their scores.

``POST /v1/experiments/run`` is job-based (202 + job id), mirroring
``review.py``/``compare.py`` -- scoring a whole benchmark is a background
operation, not something a caller waits on synchronously the way
``/v1/query`` or ``/v1/evaluate`` are. ``GET /v1/experiments/{id}/evaluation``
is the normal path to a score; ``POST /v1/evaluate`` (``api/routers/
evaluate.py``) exists only for ad-hoc debugging of a single Q&A pair outside
any experiment.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, status

from api.dependencies import ApiSettingsDep, JobServiceDep, UnitOfWorkDep
from api.exceptions.handlers import NotFoundError
from api.schemas.common import Page
from api.schemas.experiments import EvaluationResponse, ExperimentResponse, ExperimentRunRequest
from api.schemas.jobs import JobResponse
from core.db import models
from core.tasks import EXPERIMENT_TASK, experiment_detail

__all__ = ["router"]

router = APIRouter(prefix="/experiments", tags=["experiments"])


@router.post(
    "/run",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
    summary="Run a retrieval experiment",
)
def run_experiment(request: ExperimentRunRequest, jobs: JobServiceDep) -> JobResponse:
    """Score a retrieval strategy, or a full pipeline, against a benchmark.

    Returns:
        The job to poll. Its ``result_ref`` is the new experiment's id once
        the job succeeds -- an experiment is an entity with its own home
        (``GET /v1/experiments/{id}``), unlike a literature review or
        comparison, which store a document instead.
    """
    config = request.pipeline_config
    job = jobs.enqueue(
        models.JobType.EXPERIMENT,
        EXPERIMENT_TASK,
        config,
        request.dataset,
        request.k,
        request.repeats,
        detail=experiment_detail(config, request.dataset),
    )
    return JobResponse.from_domain(job)


@router.get("", response_model=Page[ExperimentResponse], summary="List experiments")
def list_experiments(
    api_settings: ApiSettingsDep,
    unit_of_work: UnitOfWorkDep,
    limit: int | None = Query(default=None, ge=1, description="Page size."),
    offset: int = Query(default=0, ge=0, description="Items to skip."),
) -> Page[ExperimentResponse]:
    """Return a page of experiments, newest first."""
    size = _page_size(limit, api_settings.page_size, api_settings.max_page_size)
    with unit_of_work() as uow:
        experiments = uow.experiments.list(limit=size, offset=offset)
        return Page[ExperimentResponse](
            items=[ExperimentResponse.from_domain(experiment) for experiment in experiments],
            total=uow.experiments.count(),
            limit=size,
            offset=offset,
        )


@router.get("/{experiment_id}", response_model=ExperimentResponse, summary="Get an experiment")
def get_experiment(experiment_id: uuid.UUID, unit_of_work: UnitOfWorkDep) -> ExperimentResponse:
    """Return what was run."""
    with unit_of_work() as uow:
        experiment = uow.experiments.get(experiment_id)
        if experiment is None:
            raise NotFoundError(f"No experiment with id {experiment_id}.")
        return ExperimentResponse.from_domain(experiment)


@router.get(
    "/{experiment_id}/evaluation",
    response_model=EvaluationResponse,
    summary="Get an experiment's evaluation",
)
def get_evaluation(experiment_id: uuid.UUID, unit_of_work: UnitOfWorkDep) -> EvaluationResponse:
    """Return how the experiment scored.

    Raises:
        NotFoundError: If the experiment does not exist, or exists but has not
            been scored yet -- both read as 404, since the run and its score
            are written atomically (:mod:`core.evaluation.experiment`) and so
            an experiment with no evaluation means the job has not reached
            that point, not that this is a different kind of missing.
    """
    with unit_of_work() as uow:
        if uow.experiments.get(experiment_id) is None:
            raise NotFoundError(f"No experiment with id {experiment_id}.")
        evaluation = uow.experiments.get_evaluation(experiment_id)
        if evaluation is None:
            raise NotFoundError(f"Experiment {experiment_id} has not been evaluated yet.")
        return EvaluationResponse.from_domain(evaluation)


def _page_size(requested: int | None, default: int, maximum: int) -> int:
    """Clamp a requested page size, defaulting when none was asked for.

    Clamped rather than rejected: a client asking for 500 wants as many as it
    can have, and refusing the request outright serves nobody.
    """
    return min(requested if requested is not None else default, maximum)
