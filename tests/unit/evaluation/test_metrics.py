"""Unit tests for retrieval metrics.

No retriever, database or model is real here -- what these pin is that the
arithmetic matches the standard IR definitions (TREC-style Precision@K divides
by k, not by however many results came back; nDCG uses graded, not binary,
relevance), since a subtly wrong formula would report a passing score for a
retriever that is not actually finding the right passages.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from core.chunking.chunk import make_chunk_id
from core.evaluation.benchmark import BenchmarkQuery, RelevanceLabel, RetrievalBenchmark
from core.evaluation.metrics import QueryScore, RetrievalReport, evaluate, score_query
from core.retrieval.vector_store.base import SearchResult
from tests.unit.agents.stubs import CHECKSUM, StubRetriever, passages

CHUNKING = {"strategy": "recursive", "chunk_size": "1000", "chunk_overlap": "150"}


def chunk_id(index: int) -> str:
    return make_chunk_id(CHECKSUM, index)


def query(grades: dict[int, int], *, id: str = "q0001", text: str = "What?") -> BenchmarkQuery:
    return BenchmarkQuery(
        id=id,
        text=text,
        labels=tuple(
            RelevanceLabel(chunk_id=chunk_id(index), grade=grade) for index, grade in grades.items()
        ),
        source_chunk_id=chunk_id(next(iter(grades))),
        paper_checksum=CHECKSUM,
    )


class TestRecall:
    def test_every_relevant_chunk_found_is_perfect_recall(self) -> None:
        score = score_query([chunk_id(0), chunk_id(1)], query({0: 2, 1: 1}), k=2)

        assert score.recall == 1.0

    def test_missing_a_relevant_chunk_lowers_recall_proportionally(self) -> None:
        score = score_query([chunk_id(0), chunk_id(9)], query({0: 2, 1: 1}), k=2)

        assert score.recall == 0.5

    def test_a_relevant_chunk_past_k_is_not_found(self) -> None:
        """The metric is "at k" -- what a generation prompt would actually see,
        not everything a retriever could produce if asked for more."""
        score = score_query([chunk_id(9), chunk_id(0)], query({0: 2}), k=1)

        assert score.recall == 0.0

    def test_no_relevant_chunk_retrieved_is_zero(self) -> None:
        score = score_query([chunk_id(8), chunk_id(9)], query({0: 2}), k=2)

        assert score.recall == 0.0


class TestPrecision:
    def test_divides_by_k_not_by_how_many_came_back(self) -> None:
        """Standard TREC Precision@K: a retriever that returns fewer than k is
        not let off the hook for the slots it left empty."""
        score = score_query([chunk_id(0)], query({0: 2}), k=5)

        assert score.precision == pytest.approx(1 / 5)

    def test_a_full_page_of_relevant_results_is_perfect(self) -> None:
        score = score_query([chunk_id(0), chunk_id(1)], query({0: 2, 1: 2}), k=2)

        assert score.precision == 1.0

    def test_an_irrelevant_result_lowers_it(self) -> None:
        score = score_query([chunk_id(0), chunk_id(9)], query({0: 2}), k=2)

        assert score.precision == 0.5


class TestReciprocalRank:
    def test_a_relevant_chunk_first_scores_one(self) -> None:
        score = score_query([chunk_id(0), chunk_id(9)], query({0: 2}), k=2)

        assert score.reciprocal_rank == 1.0

    def test_a_relevant_chunk_second_scores_one_half(self) -> None:
        score = score_query([chunk_id(9), chunk_id(0)], query({0: 2}), k=2)

        assert score.reciprocal_rank == 0.5

    def test_no_relevant_chunk_in_range_scores_zero(self) -> None:
        score = score_query([chunk_id(8), chunk_id(9)], query({0: 2}), k=2)

        assert score.reciprocal_rank == 0.0

    def test_only_the_first_hit_counts(self) -> None:
        """MRR asks "how far to the first good result", not how many there are."""
        first = score_query([chunk_id(0), chunk_id(1)], query({0: 2, 1: 2}), k=2)
        second = score_query([chunk_id(9), chunk_id(0)], query({0: 2, 1: 2}), k=2)

        assert first.reciprocal_rank == 1.0
        assert second.reciprocal_rank == 0.5


class TestNdcg:
    def test_the_ideal_ordering_scores_one(self) -> None:
        """Retrieved in exactly best-grade-first order: DCG equals IDCG."""
        score = score_query(
            [chunk_id(0), chunk_id(1), chunk_id(2)],
            query({0: 2, 1: 1, 2: 1}),
            k=3,
        )

        assert score.ndcg == pytest.approx(1.0)

    def test_a_worse_ordering_scores_less_than_one(self) -> None:
        """The grade-2 chunk pushed to last position costs real ground -- graded
        relevance is the point of nDCG over Recall/Precision."""
        ideal = score_query([chunk_id(0), chunk_id(1), chunk_id(2)], query({0: 2, 1: 1, 2: 1}), k=3)
        reordered = score_query(
            [chunk_id(1), chunk_id(2), chunk_id(0)], query({0: 2, 1: 1, 2: 1}), k=3
        )

        assert 0.0 < reordered.ndcg < ideal.ndcg

    def test_finding_nothing_relevant_scores_zero(self) -> None:
        score = score_query([chunk_id(8), chunk_id(9)], query({0: 2}), k=2)

        assert score.ndcg == 0.0

    def test_a_grade_two_hit_outweighs_two_grade_one_hits_in_the_same_slot(self) -> None:
        """Exponential gain: the point of grading relevance 0-2 instead of
        0/1 (core.evaluation.benchmark.MAX_GRADE) is that a direct answer is
        worth more than merely-useful context, not just "more than nothing"."""
        direct_answer_first = score_query([chunk_id(0)], query({0: 2, 1: 1}), k=1)
        context_first = score_query([chunk_id(1)], query({0: 2, 1: 1}), k=1)

        assert direct_answer_first.ndcg > context_first.ndcg


class TestScoreQueryValidation:
    def test_k_below_one_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="k"):
            score_query([chunk_id(0)], query({0: 2}), k=0)


class TestEvaluate:
    def test_calls_the_retriever_with_each_querys_text(self) -> None:
        retriever = StubRetriever(passages("The sky is blue."))
        benchmark = RetrievalBenchmark(
            schema_version=1,
            chunking=CHUNKING,
            papers=(),
            queries=(query({0: 2}, id="q0001", text="What color is the sky?"),),
        )

        evaluate(retriever, benchmark, strategy="dense", k=5)

        assert retriever.calls[0].query == "What color is the sky?"
        assert retriever.calls[0].k == 5

    def test_reports_the_given_strategy_name_and_k(self) -> None:
        retriever = StubRetriever(())
        benchmark = RetrievalBenchmark(
            schema_version=1,
            chunking=CHUNKING,
            papers=(),
            queries=(query({0: 2}),),
        )

        report = evaluate(retriever, benchmark, strategy="bm25", k=3)

        assert (report.strategy, report.k) == ("bm25", 3)

    def test_one_score_per_query(self) -> None:
        retriever = StubRetriever(passages("x"))
        benchmark = RetrievalBenchmark(
            schema_version=1,
            chunking=CHUNKING,
            papers=(),
            queries=(
                query({0: 2}, id="q0001"),
                query({0: 2}, id="q0002"),
            ),
        )

        report = evaluate(retriever, benchmark, strategy="dense")

        assert [score.query_id for score in report.queries] == ["q0001", "q0002"]

    def test_the_aggregate_is_the_mean_of_the_per_query_scores(self) -> None:
        by_query: dict[str, Sequence[SearchResult]] = {
            "Q1": passages("relevant", checksum=CHECKSUM)[:1],
            "Q2": (),
        }
        # Q1 finds its one relevant chunk (index 0); Q2 finds nothing.
        retriever = StubRetriever(by_query=by_query)
        benchmark = RetrievalBenchmark(
            schema_version=1,
            chunking=CHUNKING,
            papers=(),
            queries=(
                query({0: 2}, id="q0001", text="Q1"),
                query({0: 2}, id="q0002", text="Q2"),
            ),
        )

        report = evaluate(retriever, benchmark, strategy="dense", k=1)

        assert report.recall == pytest.approx(0.5)


class TestRetrievalReport:
    def report(self, *scores: QueryScore) -> RetrievalReport:
        return RetrievalReport(strategy="dense", k=10, queries=scores)

    def test_an_empty_report_scores_zero_rather_than_dividing_by_zero(self) -> None:
        report = self.report()

        assert (report.recall, report.precision, report.mrr, report.ndcg) == (0.0, 0.0, 0.0, 0.0)

    def test_aggregates_are_averaged_not_summed(self) -> None:
        report = self.report(
            QueryScore(query_id="q1", recall=1.0, precision=1.0, reciprocal_rank=1.0, ndcg=1.0),
            QueryScore(query_id="q2", recall=0.0, precision=0.0, reciprocal_rank=0.0, ndcg=0.0),
        )

        assert report.recall == 0.5

    def test_render_names_the_strategy_and_depth(self) -> None:
        report = self.report(
            QueryScore(query_id="q1", recall=1.0, precision=1.0, reciprocal_rank=1.0, ndcg=1.0)
        )

        rendered = report.render()

        assert "dense" in rendered
        assert "@10" in rendered
        assert "100%" in rendered
