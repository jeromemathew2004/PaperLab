"""Unit tests for the offline CI regression gate.

No model or database runs here -- what these pin is the parts that do not need
one: the fixture and baseline file formats round-trip, the pass/fail arithmetic
matches "nDCG dropped by more than the allowed amount", and a fixture missing a
labelled chunk fails loudly before anything is embedded. The end-to-end path
through :func:`~core.evaluation.regression_gate.build_dense_retriever` needs a
real embedder and is covered separately as an ``integration`` test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.chunking.chunk import make_chunk_id
from core.evaluation.benchmark import BenchmarkQuery, RelevanceLabel, RetrievalBenchmark
from core.evaluation.metrics import QueryScore, RetrievalReport
from core.evaluation.regression_gate import (
    Baseline,
    GateResult,
    load_baseline,
    load_corpus_fixture,
    run_gate,
    write_baseline,
    write_corpus_fixture,
)
from tests.unit.agents.stubs import CHECKSUM, passages

CHUNKING = {"strategy": "recursive", "chunk_size": "1000", "chunk_overlap": "150"}


def chunk_id(index: int) -> str:
    return make_chunk_id(CHECKSUM, index)


def benchmark(*grades: tuple[int, int]) -> RetrievalBenchmark:
    """A one-query benchmark labelling the given (index, grade) pairs."""
    labels = tuple(RelevanceLabel(chunk_id=chunk_id(index), grade=grade) for index, grade in grades)
    query = BenchmarkQuery(
        id="q0001",
        text="What?",
        labels=labels,
        source_chunk_id=chunk_id(grades[0][0]),
        paper_checksum=CHECKSUM,
    )
    return RetrievalBenchmark(schema_version=1, chunking=CHUNKING, papers=(), queries=(query,))


def chunks_from(*texts: str) -> tuple:
    return tuple(result.chunk for result in passages(*texts))


class TestCorpusFixtureRoundTrip:
    def test_a_written_fixture_reads_back_identically(self, tmp_path: Path) -> None:
        chunks = chunks_from("First passage.", "Second passage.")
        path = tmp_path / "corpus.json"

        write_corpus_fixture(chunks, path)
        loaded = load_corpus_fixture(path)

        assert loaded == tuple(sorted(chunks, key=lambda chunk: chunk.id))

    def test_section_kind_survives_the_round_trip(self, tmp_path: Path) -> None:
        chunks = chunks_from("Text.")
        path = tmp_path / "corpus.json"

        write_corpus_fixture(chunks, path)
        (loaded,) = load_corpus_fixture(path)

        assert loaded.section == chunks[0].section

    def test_a_missing_fixture_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_corpus_fixture(tmp_path / "does-not-exist.json")


class TestBaselineRoundTrip:
    def test_a_written_baseline_reads_back_identically(self, tmp_path: Path) -> None:
        baseline = Baseline(strategy="dense", k=10, ndcg=0.68, recall=0.7, precision=0.34, mrr=0.86)
        path = tmp_path / "baseline.json"

        write_baseline(baseline, path)

        assert load_baseline(path) == baseline

    def test_a_missing_baseline_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_baseline(tmp_path / "does-not-exist.json")


_BASELINE = Baseline(strategy="dense", k=10, ndcg=0.70, recall=0.7, precision=0.3, mrr=0.8)


class TestGateResult:
    def _report(self, ndcg: float, *, k: int = 10) -> RetrievalReport:
        score = QueryScore(
            query_id="q0001", recall=1.0, precision=1.0, reciprocal_rank=1.0, ndcg=ndcg
        )
        return RetrievalReport(strategy="dense", k=k, queries=(score,))

    def _result(self, ndcg: float, *, max_ndcg_drop: float = 0.02) -> GateResult:
        return GateResult(
            report=self._report(ndcg), baseline=_BASELINE, max_ndcg_drop=max_ndcg_drop
        )

    def test_an_unchanged_score_passes(self) -> None:
        result = self._result(0.70)

        assert result.passed
        assert result.drop == pytest.approx(0.0)

    def test_a_rise_passes(self) -> None:
        result = self._result(0.75)

        assert result.passed
        assert result.drop < 0

    def test_a_drop_within_tolerance_passes(self) -> None:
        assert self._result(0.69).passed

    def test_a_drop_past_tolerance_fails(self) -> None:
        assert not self._result(0.67).passed

    def test_render_names_the_verdict(self) -> None:
        assert "FAIL" in self._result(0.67).render()


class TestRunGateValidatesTheFixtureFirst:
    def test_a_labelled_chunk_missing_from_the_corpus_raises_before_embedding(self) -> None:
        """The fixture and the labelled set are two separate committed files that
        can drift apart -- a missing chunk must fail loudly rather than silently
        lowering every score, and it must do so without needing a real embedder,
        so this stays a fast unit test rather than an integration one."""
        empty_corpus: tuple = ()
        one_query_benchmark = benchmark((0, 2))

        with pytest.raises(ValueError, match="not in the corpus fixture"):
            run_gate(corpus=empty_corpus, benchmark=one_query_benchmark, baseline=_BASELINE)
