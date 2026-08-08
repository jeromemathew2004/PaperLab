"""Running a retrieval experiment and persisting it.

``system_design_document.md`` §7's ``POST /v1/experiments/run``. v1 scores
retrieval only (:mod:`core.evaluation.metrics`) -- a generation experiment
would need mean +/- std over >= 3 repeated judge calls against some set of
questions (``PRD.md`` §9), and *which* questions is a real, separate design
decision this module deliberately does not make. Retrieval reuses
``benchmarks/retrieval/v1.json`` as-is and needs no new design at all.

**Handed a built ``Retriever``, not settings.** Every other module under
``core/evaluation/`` is given its dependencies rather than importing
``core.services`` to build them -- keeping the composition root the only place
``AppSettings`` becomes concrete objects, and this module importable without
circularity. The caller (``core.tasks.run_experiment``) resolves
``pipeline_config`` into a retriever before calling in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.db import models
from core.db.unit_of_work import UnitOfWorkFactory
from core.evaluation.benchmark import DEFAULT_DATASET, load_benchmark
from core.evaluation.metrics import DEFAULT_K, RetrievalReport, evaluate
from core.retrieval.base import Retriever

__all__ = ["run_retrieval_experiment"]


def run_retrieval_experiment(
    retriever: Retriever,
    unit_of_work: UnitOfWorkFactory,
    *,
    pipeline_config: dict[str, Any],
    dataset_ref: str | None = None,
    k: int = DEFAULT_K,
) -> models.Experiment:
    """Score ``retriever`` against a benchmark and persist the run.

    Args:
        retriever: Already built from ``pipeline_config`` by the caller.
        unit_of_work: Opens the transaction the ``Experiment`` and
            ``Evaluation`` rows are written in, atomically -- a run is never
            recorded without its score, or scored without being recorded.
        pipeline_config: Recorded verbatim on the ``Experiment`` row. Read for
            ``"retriever"`` to label the report; any other keys pass through
            unused here but preserved for the record.
        dataset_ref: Path to a benchmark JSON file. ``None`` uses
            :data:`~core.evaluation.benchmark.DEFAULT_DATASET`.
        k: Depth every metric is computed at.

    Returns:
        The persisted ``Experiment``; its ``Evaluation`` is already written
        and retrievable through the same unit of work.
    """
    resolved_ref = dataset_ref or str(DEFAULT_DATASET)
    benchmark = load_benchmark(Path(resolved_ref))
    strategy = str(pipeline_config.get("retriever") or retriever.__class__.__name__)
    report = evaluate(retriever, benchmark, strategy=strategy, k=k)

    with unit_of_work() as uow:
        experiment = uow.experiments.create(
            pipeline_config=pipeline_config, dataset_ref=resolved_ref
        )
        uow.experiments.record_evaluation(experiment.id, metrics=_metrics_payload(report))
        return experiment


def _metrics_payload(report: RetrievalReport) -> dict[str, float]:
    """Flatten a report into the JSONB shape ``Evaluation.metrics`` stores.

    Keys name their own depth (``recall_at_10``) rather than relying on a
    sibling column, so the blob reads correctly even in isolation from the
    row that produced it.
    """
    return {
        f"recall_at_{report.k}": report.recall,
        f"precision_at_{report.k}": report.precision,
        "mrr": report.mrr,
        f"ndcg_at_{report.k}": report.ndcg,
    }
