"""Scoring a retrieval strategy against labelled ground truth.

Recall@K, Precision@K, MRR and nDCG@K are arithmetic over a labelled
:class:`~core.evaluation.benchmark.RetrievalBenchmark` -- meaningless without
one, which is why :mod:`core.evaluation.benchmark` and
:mod:`core.evaluation.labelling` exist first (``PRD.md`` §8).

**nDCG uses the benchmark's graded relevance, not a collapsed yes/no.** Labels
run 0-:data:`~core.evaluation.benchmark.MAX_GRADE` -- a chunk that answers the
question outranks one that is merely useful context, and Recall/Precision
(which only ask "was this chunk labelled relevant at all") cannot make that
distinction. Grading was chosen in :mod:`core.evaluation.benchmark` for exactly
this; nDCG is the metric that actually spends it.

**Scored per query, then averaged -- never pooled.** Pooling every query's
retrieved chunks into one set before scoring would let a handful of easy,
well-covered queries hide a strategy failing outright on a hard one. Same
principle :mod:`core.evaluation.metadata` applies to bibliographic scoring,
applied here to retrieval.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from core.evaluation.benchmark import BenchmarkQuery, RetrievalBenchmark
from core.retrieval.base import Retriever

__all__ = [
    "DEFAULT_K",
    "QueryScore",
    "RetrievalReport",
    "evaluate",
    "score_query",
]

DEFAULT_K = 10
"""Matches ``PRD.md`` §12's success targets (nDCG@10 >= 0.7, Recall@10 >= 0.8)
-- the depth the project's own criteria are stated at, not a round number
picked here."""

_LEADER_WIDTH = 22


@dataclass(frozen=True, slots=True)
class QueryScore:
    """One query's scores at one depth."""

    query_id: str
    recall: float
    precision: float
    reciprocal_rank: float
    ndcg: float


@dataclass(frozen=True, slots=True)
class RetrievalReport:
    """A retriever's scores over a whole benchmark, at one depth.

    Per-query scores are kept, not just the aggregate: a strategy comparison
    that disagrees on the mean and nothing else cannot say *which* queries
    moved, and that is usually the more useful fact.
    """

    strategy: str
    k: int
    queries: tuple[QueryScore, ...]

    @property
    def recall(self) -> float:
        return _mean(score.recall for score in self.queries)

    @property
    def precision(self) -> float:
        return _mean(score.precision for score in self.queries)

    @property
    def mrr(self) -> float:
        return _mean(score.reciprocal_rank for score in self.queries)

    @property
    def ndcg(self) -> float:
        return _mean(score.ndcg for score in self.queries)

    def render(self) -> str:
        """The report, for a human and for a failing regression gate's message."""
        lines = [f"Retrieval Evaluation -- {self.strategy} @ {self.k}", ""]
        lines.append(_leader(f"Recall@{self.k}", _percent(self.recall)))
        lines.append(_leader(f"Precision@{self.k}", _percent(self.precision)))
        lines.append(_leader("MRR", _percent(self.mrr)))
        lines.append(_leader(f"nDCG@{self.k}", _percent(self.ndcg)))
        lines.append("")
        lines.append(_leader("Queries", str(len(self.queries))))
        return "\n".join(lines)


def score_query(retrieved: Sequence[str], query: BenchmarkQuery, k: int) -> QueryScore:
    """Score one query's ranked results against its ground truth.

    Args:
        retrieved: Chunk ids in rank order, best first -- what a retriever
            actually returned. May be shorter than ``k`` (a small corpus, or a
            strategy that genuinely found less than asked for); Precision@K
            counts the shortfall against the score rather than around it,
            matching the standard TREC definition (divide by ``k``, not by
            however many came back).
        query: The ground truth to score against.
        k: Depth. Every metric here is "at k" -- a result past this position
            is not considered, matching what a generation prompt actually sees
            (``core/generation``'s own ``DEFAULT_TOP_N``).

    Returns:
        This query's scores, independent of every other query -- see the
        module docstring on why these are never pooled before averaging.

    Raises:
        ValueError: If ``k`` < 1.
    """
    if k < 1:
        raise ValueError(f"k must be at least 1; got {k}.")
    top_k = tuple(retrieved[:k])
    relevant = query.relevant_chunk_ids
    hits = sum(1 for chunk_id in top_k if chunk_id in relevant)

    reciprocal_rank = 0.0
    for position, chunk_id in enumerate(top_k, start=1):
        if chunk_id in relevant:
            reciprocal_rank = 1.0 / position
            break

    return QueryScore(
        query_id=query.id,
        recall=hits / len(relevant),
        precision=hits / k,
        reciprocal_rank=reciprocal_rank,
        ndcg=_ndcg(top_k, query, k),
    )


def evaluate(
    retriever: Retriever,
    benchmark: RetrievalBenchmark,
    *,
    strategy: str,
    k: int = DEFAULT_K,
) -> RetrievalReport:
    """Run ``retriever`` over every query in ``benchmark`` and score it.

    Args:
        retriever: The strategy under test. Comparing dense against BM25
            against hybrid is this project's central experiment (``PRD.md``
            §5a) -- call this once per strategy and compare the reports.
        benchmark: Labelled ground truth. A chunk it labels that the corpus no
            longer contains silently lowers every score rather than raising;
            check
            :meth:`~core.evaluation.benchmark.RetrievalBenchmark.missing_chunk_ids`
            first if that is a live possibility for this corpus.
        strategy: A label for the report -- the registered name (``"dense"``,
            ``"bm25"``, ``"hybrid"``) rather than inferred from the class, so
            it matches the vocabulary ``core/registry.py`` and every other
            report already use.
        k: Depth every metric is computed at. Two reports are only comparable
            at the same ``k``.

    Returns:
        One score per query plus the strategy's aggregate.
    """
    scores = tuple(
        score_query(
            [result.chunk.id for result in retriever.retrieve(query.text, k=k)],
            query,
            k,
        )
        for query in benchmark.queries
    )
    return RetrievalReport(strategy=strategy, k=k, queries=scores)


def _ndcg(top_k: Sequence[str], query: BenchmarkQuery, k: int) -> float:
    """Normalised discounted cumulative gain over graded relevance.

    Ideal DCG is computed from every grade the query carries, not only what
    was retrieved -- the ideal ranking is "what a perfect retriever would have
    returned", which is exactly the query's own best ``k`` grades, best first.
    A query's labels are guaranteed non-empty by
    :func:`~core.evaluation.benchmark.load_benchmark`, so IDCG is never zero
    for a benchmark loaded the normal way.
    """
    dcg = sum(
        _gain(query.grade_of(chunk_id)) / _discount(position)
        for position, chunk_id in enumerate(top_k, start=1)
    )
    ideal_grades = sorted((label.grade for label in query.labels), reverse=True)[:k]
    idcg = sum(
        _gain(grade) / _discount(position) for position, grade in enumerate(ideal_grades, start=1)
    )
    return dcg / idcg if idcg else 0.0


def _gain(grade: int) -> float:
    """2^grade - 1: a grade-2 chunk is worth 3x a grade-1 one, not 2x -- the
    standard exponential gain that makes nDCG reward the *best* match, not
    merely *a* match."""
    return float(2**grade - 1)


def _discount(position: int) -> float:
    """log2(position + 1): a hit at rank 1 counts in full; further down counts
    less, smoothly rather than by a hard cutoff."""
    return math.log2(position + 1)


def _mean(values: Iterable[float]) -> float:
    materialized = list(values)
    return sum(materialized) / len(materialized) if materialized else 0.0


def _leader(label: str, value: str) -> str:
    """``Recall@10..............80%`` -- label, dot leader, value."""
    return f"{label}{'.' * max(1, _LEADER_WIDTH - len(label))}{value}"


def _percent(value: float) -> str:
    """A percentage without trailing noise: ``100%``, ``87.5%``."""
    percentage = value * 100
    rendered = f"{percentage:.1f}".removesuffix(".0")
    return f"{rendered}%"
