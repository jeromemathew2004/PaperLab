"""Unit tests for the retrieval ground-truth set and its loader.

Every check here exists because the alternative is *metrics that look fine and
mean nothing*. Recall@K is arithmetic over labels: a duplicated query id, a grade
out of range, a query with nothing relevant, or chunk ids from a different
chunking all produce a number rather than an error, and the number is wrong in a
direction nobody notices. So the loader refuses them at the door.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from core.evaluation.benchmark import (
    MAX_GRADE,
    BenchmarkQuery,
    CorpusPaper,
    RelevanceLabel,
    RetrievalBenchmark,
    load_benchmark,
    sample_for_validation,
    write_benchmark,
)

CHUNKING = {"strategy": "recursive", "chunk_size": "1000", "chunk_overlap": "150"}


def payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": 1,
        "chunking": CHUNKING,
        "papers": [{"checksum": "a" * 64, "title": "A Paper", "chunk_count": 12}],
        "queries": [
            {
                "id": "q0001",
                "text": "How many encoder layers are used?",
                "paper_checksum": "a" * 64,
                "source_chunk_id": "aaaaaaaa-0003",
                "validated": False,
                "labels": [
                    {"chunk_id": "aaaaaaaa-0003", "grade": 2},
                    {"chunk_id": "aaaaaaaa-0007", "grade": 1},
                ],
            }
        ],
    }
    base.update(overrides)
    return base


def written(tmp_path: Path, **overrides: Any) -> Path:
    path = tmp_path / "bench.json"
    path.write_text(json.dumps(payload(**overrides)), encoding="utf-8")
    return path


class TestLoading:
    def test_reads_queries_and_labels(self, tmp_path: Path) -> None:
        benchmark = load_benchmark(written(tmp_path))

        assert len(benchmark.queries) == 1
        assert benchmark.queries[0].grade_of("aaaaaaaa-0003") == 2

    def test_an_unlabelled_chunk_grades_zero(self, tmp_path: Path) -> None:
        benchmark = load_benchmark(written(tmp_path))

        assert benchmark.queries[0].grade_of("never-labelled") == 0

    def test_relevant_ids_exclude_zero_grades(self, tmp_path: Path) -> None:
        benchmark = load_benchmark(written(tmp_path))

        assert benchmark.queries[0].relevant_chunk_ids == {"aaaaaaaa-0003", "aaaaaaaa-0007"}

    def test_a_missing_file_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_benchmark(tmp_path / "absent.json")


class TestTheLoaderRefusesUnscorableSets:
    def test_no_queries(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="no queries"):
            load_benchmark(written(tmp_path, queries=[]))

    def test_a_query_with_nothing_relevant(self, tmp_path: Path) -> None:
        """It scores zero for every strategy, so it measures nothing while
        dragging every mean down equally."""
        queries = payload()["queries"]
        queries[0]["labels"] = [{"chunk_id": "aaaaaaaa-0003", "grade": 0}]

        with pytest.raises(ValueError, match="no relevant chunk"):
            load_benchmark(written(tmp_path, queries=queries))

    def test_a_grade_outside_the_scale(self, tmp_path: Path) -> None:
        queries = payload()["queries"]
        queries[0]["labels"] = [{"chunk_id": "aaaaaaaa-0003", "grade": MAX_GRADE + 1}]

        with pytest.raises(ValueError, match="grades run"):
            load_benchmark(written(tmp_path, queries=queries))

    def test_the_same_chunk_labelled_twice(self, tmp_path: Path) -> None:
        """Two grades for one pair silently double its weight in nDCG."""
        queries = payload()["queries"]
        queries[0]["labels"] = [
            {"chunk_id": "aaaaaaaa-0003", "grade": 2},
            {"chunk_id": "aaaaaaaa-0003", "grade": 1},
        ]

        with pytest.raises(ValueError, match="same chunk twice"):
            load_benchmark(written(tmp_path, queries=queries))

    def test_duplicate_query_ids(self, tmp_path: Path) -> None:
        queries = payload()["queries"] * 2

        with pytest.raises(ValueError, match="repeats query id"):
            load_benchmark(written(tmp_path, queries=queries))

    def test_an_empty_question(self, tmp_path: Path) -> None:
        queries = payload()["queries"]
        queries[0]["text"] = "   "

        with pytest.raises(ValueError, match="no text"):
            load_benchmark(written(tmp_path, queries=queries))

    def test_a_set_that_does_not_record_its_chunking(self, tmp_path: Path) -> None:
        """Chunk ids are indices into a chunking. Without knowing which, a stale
        id points at the wrong text rather than at nothing — and no error fires."""
        path = tmp_path / "bench.json"
        body = payload()
        del body["chunking"]
        path.write_text(json.dumps(body), encoding="utf-8")

        with pytest.raises(ValueError, match="chunking configuration"):
            load_benchmark(path)


class TestStaleness:
    def benchmark(self) -> RetrievalBenchmark:
        return RetrievalBenchmark(
            schema_version=1,
            chunking=CHUNKING,
            papers=(CorpusPaper(checksum="a" * 64, title="A Paper", chunk_count=2),),
            queries=(
                BenchmarkQuery(
                    id="q0001",
                    text="A question?",
                    labels=(RelevanceLabel(chunk_id="present", grade=2),),
                    source_chunk_id="present",
                    paper_checksum="a" * 64,
                ),
            ),
        )

    def test_labels_pointing_at_absent_chunks_are_reported(self) -> None:
        """A stale label lowers recall for every strategy at once, which reads as
        'retrieval got worse' rather than 'the dataset is out of date'."""
        assert self.benchmark().missing_chunk_ids(["something-else"]) == {"present"}

    def test_a_current_dataset_reports_nothing_missing(self) -> None:
        assert self.benchmark().missing_chunk_ids(["present", "other"]) == frozenset()


class TestValidationSample:
    def queries(self, count: int) -> tuple[BenchmarkQuery, ...]:
        return tuple(
            BenchmarkQuery(
                id=f"q{index:04d}",
                text=f"Question {index}?",
                labels=(RelevanceLabel(chunk_id=f"c{index}", grade=2),),
                source_chunk_id=f"c{index}",
                paper_checksum="a" * 64,
            )
            for index in range(count)
        )

    def test_it_takes_the_documented_fifth(self) -> None:
        assert len(sample_for_validation(self.queries(20))) == 4

    def test_it_is_deterministic(self) -> None:
        """A second reviewer must check the same queries as the first."""
        queries = self.queries(20)

        assert sample_for_validation(queries) == sample_for_validation(queries)

    def test_a_tiny_set_still_gets_one(self) -> None:
        assert len(sample_for_validation(self.queries(2))) == 1

    def test_an_empty_set_yields_nothing(self) -> None:
        assert sample_for_validation(()) == ()


class TestSummaryAndRoundTrip:
    def test_validated_fraction_counts_only_checked_queries(self, tmp_path: Path) -> None:
        queries = payload()["queries"]
        queries.append({**queries[0], "id": "q0002", "validated": True})

        benchmark = load_benchmark(written(tmp_path, queries=queries))

        assert benchmark.validated_fraction == 0.5

    def test_writing_then_reading_preserves_the_set(self, tmp_path: Path) -> None:
        original = load_benchmark(written(tmp_path))
        path = tmp_path / "round-trip.json"

        write_benchmark(original, path)

        assert load_benchmark(path) == original

    def test_the_summary_states_size_and_validation(self, tmp_path: Path) -> None:
        summary = load_benchmark(written(tmp_path)).summary()

        assert "1 queries" in summary
        assert "0% validated" in summary
