"""Running an experiment -- retrieval only, or the full pipeline -- and persisting it.

``system_design_document.md`` §7's ``POST /v1/experiments/run``.
:func:`run_retrieval_experiment` scores a bare retriever
(:mod:`core.evaluation.metrics`) against ``benchmarks/retrieval/v1.json``, no
new design needed. :func:`run_generation_experiment` is what makes a
*pipeline strategy* (``linear`` vs ``agentic``) comparable rather than only a
retriever: it drives ``RAGEngine.ask()`` end to end and adds Faithfulness,
Answer Relevance and latency, reported per ``PRD.md`` §9 as mean +/- std over
repeated runs. Both reuse the *same* labelled benchmark's query text as the
question set -- generation needs one, and inventing a second dataset format
for it would be a new design this module does not need either.

**Handed built dependencies, not settings.** Every other module under
``core/evaluation/`` is given its dependencies rather than importing
``core.services`` to build them -- keeping the composition root the only place
``AppSettings`` becomes concrete objects, and this module importable without
circularity. The caller (``core.tasks.run_experiment``) resolves
``pipeline_config`` into a retriever or an engine before calling in.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import stdev
from typing import Any

from core.db import models
from core.db.unit_of_work import UnitOfWorkFactory
from core.engine import RAGEngine
from core.evaluation.benchmark import DEFAULT_DATASET, RetrievalBenchmark, load_benchmark
from core.evaluation.generation import score_faithfulness, score_relevance
from core.evaluation.metrics import DEFAULT_K, RetrievalReport, evaluate, score_query
from core.llm.base import LLMProvider
from core.llm.cache import CachingLLMProvider, JudgeCache
from core.retrieval.base import Retriever

__all__ = ["MIN_REPEATS", "run_generation_experiment", "run_retrieval_experiment"]

MIN_REPEATS = 3
"""``PRD.md`` §9: stochastic metrics are reported over at least this many runs."""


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


def run_generation_experiment(
    engine: RAGEngine,
    judge: LLMProvider,
    unit_of_work: UnitOfWorkFactory,
    *,
    pipeline_config: dict[str, Any],
    cache: JudgeCache,
    dataset_ref: str | None = None,
    k: int = DEFAULT_K,
    repeats: int = MIN_REPEATS,
) -> models.Experiment:
    """Run the full pipeline over the benchmark's questions and persist the scores.

    Unlike :func:`run_retrieval_experiment`, this drives ``engine.ask()`` end
    to end -- retrieval, reranking, generation, citation -- which is what
    makes a *pipeline strategy* (``linear`` vs ``agentic``) comparable, not
    only a retriever.

    Recall/Precision/MRR/nDCG are deterministic given a fixed corpus and are
    scored once, from the first repeat's reranked chunks. Faithfulness,
    Answer Relevance and latency are the stochastic metrics ``PRD.md`` §9
    requires repeating: each is averaged across every question once per
    repeat, and those ``repeats`` per-repeat averages are themselves reported
    as mean +/- std, with every individual repeat's average kept under an
    ``_observations`` key for later inspection rather than only the
    aggregate.

    Only the first repeat's judge calls read or write ``cache``; every later
    repeat bypasses it, so a rerun of an unchanged experiment reuses one
    repeat's judgements for free while the other ``repeats - 1`` stay
    genuinely independent measurements. See :mod:`core.llm.cache`.

    Args:
        engine: Already built from ``pipeline_config`` by the caller.
        judge: The heavy-tier provider that scores Faithfulness/Relevance.
            Wrapped in :class:`~core.llm.cache.CachingLLMProvider` internally,
            once per repeat.
        unit_of_work: Opens the transaction the ``Experiment`` and
            ``Evaluation`` rows are written in.
        pipeline_config: Recorded verbatim on the ``Experiment`` row, and
            used as part of the judge cache's key.
        cache: Shared across calls -- see :func:`~core.services.judge_cache`.
        dataset_ref: Path to a benchmark JSON file. ``None`` uses
            :data:`~core.evaluation.benchmark.DEFAULT_DATASET`.
        k: Depth retrieval metrics are scored at.
        repeats: How many times to repeat the stochastic measurements.
            ``PRD.md`` §9's floor is :data:`MIN_REPEATS`; raising it narrows
            the reported std at the cost of more judge calls.

    Returns:
        The persisted ``Experiment``; its ``Evaluation`` is already written.

    Raises:
        ValueError: If ``repeats`` < 1.
    """
    if repeats < 1:
        raise ValueError(f"repeats must be at least 1; got {repeats}.")

    resolved_ref = dataset_ref or str(DEFAULT_DATASET)
    benchmark = load_benchmark(Path(resolved_ref))

    first = _run_repeat(engine, judge, cache, pipeline_config, benchmark, bypass=False)
    faithfulness_runs = [first.faithfulness]
    relevance_runs = [first.relevance]
    latency_runs = [first.latency]
    retrieval_report = _score_retrieval(first.retrieved, benchmark, k)

    for _ in range(repeats - 1):
        repeat = _run_repeat(engine, judge, cache, pipeline_config, benchmark, bypass=True)
        faithfulness_runs.append(repeat.faithfulness)
        relevance_runs.append(repeat.relevance)
        latency_runs.append(repeat.latency)

    metrics = _generation_metrics_payload(
        faithfulness_runs, relevance_runs, latency_runs, retrieval_report
    )

    with unit_of_work() as uow:
        experiment = uow.experiments.create(
            pipeline_config=pipeline_config, dataset_ref=resolved_ref
        )
        uow.experiments.record_evaluation(experiment.id, metrics=metrics)
        return experiment


@dataclass(frozen=True, slots=True)
class _RepeatResult:
    """One repeat's per-question scores, averaged."""

    faithfulness: float
    relevance: float
    latency: float
    retrieved: dict[str, tuple[str, ...]]
    """Reranked chunk ids per query id, always populated -- only the caller's
    first repeat actually uses it (retrieval is deterministic, so scoring it
    again from a later repeat would just repeat the same answer)."""


def _run_repeat(
    engine: RAGEngine,
    judge: LLMProvider,
    cache: JudgeCache,
    pipeline_config: dict[str, Any],
    benchmark: RetrievalBenchmark,
    *,
    bypass: bool,
) -> _RepeatResult:
    """Ask every benchmark question once through ``engine`` and average the scores."""
    cached_judge = CachingLLMProvider(judge, cache, config=pipeline_config, bypass=bypass)
    faithfulness_scores: list[float] = []
    relevance_scores: list[float] = []
    latencies: list[float] = []
    retrieved: dict[str, tuple[str, ...]] = {}

    for query in benchmark.queries:
        start = time.monotonic()
        answer = engine.ask(query.text)
        latencies.append(time.monotonic() - start)

        faithfulness_scores.append(score_faithfulness(answer, cached_judge).score)
        relevance_scores.append(score_relevance(answer, cached_judge).score)
        retrieved[query.id] = tuple(result.chunk.id for result in answer.reranked_chunks)

    return _RepeatResult(
        faithfulness=_mean(faithfulness_scores),
        relevance=_mean(relevance_scores),
        latency=_mean(latencies),
        retrieved=retrieved,
    )


def _score_retrieval(
    retrieved: dict[str, tuple[str, ...]], benchmark: RetrievalBenchmark, k: int
) -> RetrievalReport:
    """Score each query's actually-retrieved (post-rerank) chunks against the benchmark.

    ``"pipeline"`` labels the strategy rather than a registered retriever
    name: what produced ``retrieved`` is the whole pipeline (retrieval plus
    whatever reranking ``pipeline_config`` configured), not a bare retriever.
    """
    scores = tuple(
        score_query(retrieved.get(query.id, ()), query, k) for query in benchmark.queries
    )
    return RetrievalReport(strategy="pipeline", k=k, queries=scores)


def _generation_metrics_payload(
    faithfulness_runs: Sequence[float],
    relevance_runs: Sequence[float],
    latency_runs: Sequence[float],
    retrieval_report: RetrievalReport,
) -> dict[str, Any]:
    """Flatten repeated-run observations and their retrieval companion into
    the JSONB shape ``Evaluation.metrics`` stores.

    Means and standard deviations are the primary numbers a caller compares
    experiments on; the ``_observations`` lists are kept alongside them so a
    surprising std can be inspected rather than only reported (``PRD.md`` §9).
    """
    return {
        "faithfulness_mean": _mean(faithfulness_runs),
        "faithfulness_std": _std(faithfulness_runs),
        "faithfulness_observations": list(faithfulness_runs),
        "relevance_mean": _mean(relevance_runs),
        "relevance_std": _std(relevance_runs),
        "relevance_observations": list(relevance_runs),
        "latency_mean": _mean(latency_runs),
        "latency_std": _std(latency_runs),
        "latency_observations": list(latency_runs),
        f"recall_at_{retrieval_report.k}": retrieval_report.recall,
        f"precision_at_{retrieval_report.k}": retrieval_report.precision,
        "mrr": retrieval_report.mrr,
        f"ndcg_at_{retrieval_report.k}": retrieval_report.ndcg,
    }


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _std(values: Sequence[float]) -> float:
    """Sample standard deviation; 0.0 for fewer than two values -- there is
    no variance to report from a single repeat."""
    return stdev(values) if len(values) >= 2 else 0.0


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
