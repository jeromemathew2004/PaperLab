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

from core.chunking.recursive import RecursiveChunker
from core.db import models
from core.db.session import build_engine as build_db_engine
from core.db.session import build_session_factory
from core.evaluation.experiment import (
    MIN_REPEATS,
    run_generation_experiment,
    run_retrieval_experiment,
)
from core.evaluation.metrics import DEFAULT_K
from core.jobs import JobResult, JobService, build_queue
from core.parser.loader import PdfLoader
from core.reindex import refresh_paper, switch_embedding_model
from core.services import (
    AppSettings,
    build_comparison_crew,
    build_engine,
    build_heavy_provider,
    build_ingestion_service,
    build_retriever,
    build_review_crew,
    build_vector_store,
    judge_cache,
    unit_of_work,
)

__all__ = [
    "COMPARE_TASK",
    "EXPERIMENT_TASK",
    "INGEST_TASK",
    "REINDEX_TASK",
    "REVIEW_TASK",
    "build_job_service",
    "compare_detail",
    "experiment_detail",
    "ingest_paper",
    "reindex_detail",
    "reindex_paper",
    "review_detail",
    "run_experiment",
    "run_literature_review",
    "run_paper_comparison",
]

INGEST_TASK = "core.tasks.ingest_paper"
"""Dotted path the API enqueues. Named here rather than written as a literal at
the call site so the path and the function cannot drift apart silently -- a
typo would otherwise surface only when a worker failed to import it."""

REINDEX_TASK = "core.tasks.reindex_paper"
"""Dotted path for reindexing, for the same reason."""

REVIEW_TASK = "core.tasks.run_literature_review"
"""Dotted path for the literature review, for the same reason."""

COMPARE_TASK = "core.tasks.run_paper_comparison"
"""Dotted path for the paper comparison, likewise."""

EXPERIMENT_TASK = "core.tasks.run_experiment"
"""Dotted path for the evaluation experiment, likewise."""


def build_job_service(settings: AppSettings | None = None) -> JobService:
    """Assemble a :class:`~core.jobs.JobService` from the environment.

    Shared by the API process (which enqueues) and the worker process (which
    reports), so both talk to the same queue and the same rows.
    """
    _ = settings  # Reserved: job storage follows DATABASE_URL, not AppSettings.
    return JobService(build_session_factory(build_db_engine()), build_queue())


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


def reindex_paper(job_id: str, paper_id: str, embedding_model: str | None = None) -> str:
    """Refresh a paper's index, or migrate it to a different embedding model.

    Args:
        job_id: The job row to update, as a string -- RQ serializes arguments.
        paper_id: The paper to reindex, as a string.
        embedding_model: ``None`` re-parses the paper's stored PDF and
            rebuilds its metadata, chunks and vectors under the currently
            configured embedding model (:func:`core.reindex.refresh_paper`).
            A registered embedder name instead embeds the paper's existing
            chunks into that model's collection, leaving its current one
            untouched (:func:`core.reindex.switch_embedding_model`).

    Returns:
        The paper id, as a string. RQ keeps this as the job's return value.

    Raises:
        Exception: Whatever the operation raised, after recording it. See the
            module docstring for why it is not swallowed.
    """
    identifier = uuid.UUID(job_id)
    jobs = build_job_service()
    jobs.mark_running(identifier)
    try:
        settings = AppSettings()
        settings.ensure_directories()
        target = uuid.UUID(paper_id)
        if embedding_model is None:
            result = refresh_paper(
                target,
                loader=PdfLoader(),
                chunker=RecursiveChunker(),
                vector_store=build_vector_store(settings),
                unit_of_work=unit_of_work(),
            )
        else:
            switched = settings.model_copy(update={"embedding_model": embedding_model})
            result = switch_embedding_model(
                target,
                vector_store=build_vector_store(switched),
                unit_of_work=unit_of_work(),
            )
    except Exception as error:
        jobs.mark_failed(identifier, error=f"{type(error).__name__}: {error}")
        raise
    jobs.mark_succeeded(identifier, result_ref=str(result.paper_id))
    return str(result.paper_id)


def reindex_detail(paper_id: str, embedding_model: str | None) -> dict[str, str]:
    """The ``detail`` a reindex job carries, so a caller polling knows what it is."""
    detail = {"kind": models.JobType.REINDEX.value, "paper_id": paper_id}
    if embedding_model:
        detail["embedding_model"] = embedding_model
    return detail


def run_literature_review(job_id: str, topic: str, max_papers: int | None = None) -> str:
    """Produce a literature review on ``topic``, reporting on the job.

    Args:
        job_id: The job row to update, as a string -- RQ serializes arguments.
        topic: What the review is about.
        max_papers: Papers to cover. ``None`` uses the crew's default.

    Returns:
        The topic, so the RQ job has a readable return value. The review itself
        is stored on the job row as a :class:`~core.jobs.JobResult`, because
        Redis expires finished jobs and a client polling later must still be
        able to read what was produced.

    Raises:
        Exception: Whatever the crew raised, after recording it. Re-raised so RQ
            moves the job to its own failed registry rather than believing the
            work succeeded.
    """
    identifier = uuid.UUID(job_id)
    jobs = build_job_service()
    jobs.mark_running(identifier)
    try:
        review = build_review_crew(AppSettings(), max_papers=max_papers).run(topic)
    except Exception as error:
        jobs.mark_failed(identifier, error=f"{type(error).__name__}: {error}")
        raise
    jobs.mark_succeeded(
        identifier,
        result=JobResult(
            type=models.JobType.LITERATURE_REVIEW.value,
            payload=review.to_payload(),
            metadata=review.metadata,
        ),
    )
    return topic


def review_detail(topic: str, max_papers: int | None) -> dict[str, str]:
    """The ``detail`` a review job carries, so a caller polling knows what it is."""
    detail = {"kind": models.JobType.LITERATURE_REVIEW.value, "topic": topic}
    if max_papers is not None:
        detail["max_papers"] = str(max_papers)
    return detail


def run_paper_comparison(job_id: str, paper_ids: list[str], focus: str | None = None) -> str:
    """Compare the named papers, reporting on the job.

    Args:
        job_id: The job row to update, as a string -- RQ serializes arguments.
        paper_ids: The papers to compare, as strings for the same reason.
        focus: What to compare them on. ``None`` uses the crew's default.

    Returns:
        The focus actually used, so the RQ job has a readable return value. The
        comparison itself is stored on the job row as a
        :class:`~core.jobs.JobResult`, because Redis expires finished jobs and a
        client polling later must still be able to read what was produced.

    Raises:
        Exception: Whatever the crew raised, after recording it. Re-raised so RQ
            moves the job to its own failed registry.
    """
    identifier = uuid.UUID(job_id)
    jobs = build_job_service()
    jobs.mark_running(identifier)
    try:
        comparison = build_comparison_crew(AppSettings()).run(
            [uuid.UUID(paper_id) for paper_id in paper_ids], focus=focus
        )
    except Exception as error:
        jobs.mark_failed(identifier, error=f"{type(error).__name__}: {error}")
        raise
    jobs.mark_succeeded(
        identifier,
        result=JobResult(
            type=models.JobType.COMPARISON.value,
            payload=comparison.to_payload(),
            metadata=comparison.metadata,
        ),
    )
    return comparison.focus


def compare_detail(paper_ids: list[str], focus: str | None) -> dict[str, str]:
    """The ``detail`` a comparison job carries, so a caller polling knows what it is."""
    detail = {"kind": models.JobType.COMPARISON.value, "papers": ", ".join(paper_ids)}
    if focus is not None:
        detail["focus"] = focus
    return detail


def run_experiment(
    job_id: str,
    pipeline_config: dict[str, str | None],
    dataset_ref: str | None = None,
    k: int = DEFAULT_K,
    repeats: int = MIN_REPEATS,
) -> str:
    """Score a retrieval strategy or a full pipeline against a benchmark.

    Retrieval only unless ``pipeline_config`` names a ``"pipeline"``
    (``linear``/``agentic``), in which case the full question-answering path
    is run and scored instead -- see :mod:`core.evaluation.experiment` for
    what each path measures. Either way ``pipeline_config`` is applied as
    overrides on top of the process's own :class:`~core.services.AppSettings`
    so unrelated settings (database, Chroma directory) still come from the
    environment rather than the request.

    Args:
        job_id: The job row to update, as a string -- RQ serializes arguments.
        pipeline_config: Overrides for ``AppSettings``, e.g.
            ``{"retriever": "hybrid", "reranker": None}`` or
            ``{"retriever": "hybrid", "reranker": None, "pipeline": "agentic"}``.
            Recorded verbatim on the ``Experiment`` row regardless of what it
            does here.
        dataset_ref: Path to a benchmark JSON file. ``None`` uses the default
            retrieval benchmark.
        k: Depth every retrieval metric is computed at.
        repeats: How many times to repeat the stochastic measurements when
            ``pipeline`` is set. Unused otherwise.

    Returns:
        The experiment id, as a string. RQ keeps this as the job's return
        value; the durable copy is the ``result_ref`` written below -- an
        experiment is an entity with its own home
        (``GET /v1/experiments/{id}``), unlike a literature review or
        comparison, which store a document instead.

    Raises:
        Exception: Whatever scoring raised, after recording it. Re-raised so
            RQ moves the job to its own failed registry rather than believing
            the work succeeded.
    """
    identifier = uuid.UUID(job_id)
    jobs = build_job_service()
    jobs.mark_running(identifier)
    try:
        settings = AppSettings().model_copy(update=pipeline_config)
        if pipeline_config.get("pipeline"):
            experiment = run_generation_experiment(
                build_engine(settings),
                build_heavy_provider(settings),
                unit_of_work(),
                pipeline_config=pipeline_config,
                cache=judge_cache(),
                dataset_ref=dataset_ref,
                k=k,
                repeats=repeats,
            )
        else:
            experiment = run_retrieval_experiment(
                build_retriever(settings),
                unit_of_work(),
                pipeline_config=pipeline_config,
                dataset_ref=dataset_ref,
                k=k,
            )
    except Exception as error:
        jobs.mark_failed(identifier, error=f"{type(error).__name__}: {error}")
        raise
    jobs.mark_succeeded(identifier, result_ref=str(experiment.id))
    return str(experiment.id)


def experiment_detail(
    pipeline_config: dict[str, str | None], dataset_ref: str | None
) -> dict[str, str]:
    """The ``detail`` an experiment job carries, so a caller polling knows what it is."""
    detail = {
        "kind": models.JobType.EXPERIMENT.value,
        "retriever": str(pipeline_config.get("retriever") or ""),
    }
    if pipeline_config.get("reranker"):
        detail["reranker"] = str(pipeline_config["reranker"])
    if pipeline_config.get("pipeline"):
        detail["pipeline"] = str(pipeline_config["pipeline"])
    if dataset_ref:
        detail["dataset"] = dataset_ref
    return detail
