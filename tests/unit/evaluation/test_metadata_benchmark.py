"""The metadata extraction benchmark, run as a regression gate.

The floors below are the accuracy actually measured when this landed, not
aspirations. They exist so that improving the parser is safe and *breaking* it is
loud: two real defects — an empty title behind a permission notice, and a year
read from a dataset name in the abstract — survived a full unit suite for days
because that suite was built from invented page text, and nobody invents a
publisher's permission notice.

**Floors ratchet up, never quietly down.** Raising one when extraction improves
locks the improvement in. Lowering one is a decision that belongs in a commit
message, not in a passing test run.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.evaluation.metadata import (
    DEFAULT_DATASET,
    REPORTED_METRICS,
    SCORED_FIELDS,
    MetadataCase,
    load_dataset,
    score_case,
    score_dataset,
)

FLOORS = {
    "title": 1.0,
    "author_precision": 1.0,
    "author_recall": 1.0,
    "author_f1": 1.0,
    "venue": 1.0,
    "year": 1.0,
}

MIN_CASES = 10
"""The corpus this gate was measured over. Ratchets up with the dataset, for the
reason in ``test_the_corpus_does_not_shrink``."""


@pytest.fixture(scope="module")
def cases() -> tuple[MetadataCase, ...]:
    return load_dataset()


class TestTheDatasetItself:
    def test_it_is_committed_and_readable(self) -> None:
        """The PDFs are git-ignored; the dataset must not be."""
        assert DEFAULT_DATASET.is_file()

    def test_every_case_carries_the_inputs_extraction_consumes(
        self, cases: tuple[MetadataCase, ...]
    ) -> None:
        """Page text *and* the information dictionary. One of these papers has an
        empty info dict and one supplies its title through it, so a dataset
        recording only page text would measure a fiction for the second."""
        assert cases
        for case in cases:
            assert case.page_text.strip()
            assert isinstance(case.info, dict)

    def test_every_case_states_ground_truth_for_every_scored_field(
        self, cases: tuple[MetadataCase, ...]
    ) -> None:
        for case in cases:
            assert set(case.expected) == set(SCORED_FIELDS), case.id

    def test_case_ids_are_unique(self, cases: tuple[MetadataCase, ...]) -> None:
        """Ids key the failure list in a report; duplicates make it ambiguous."""
        ids = [case.id for case in cases]
        assert len(ids) == len(set(ids))

    def test_the_corpus_does_not_shrink(self, cases: tuple[MetadataCase, ...]) -> None:
        """Floors ratcheting up guards one way of quietly weakening the gate.
        Deleting the paper that fails is the other, and a hundred-percent score
        over a corpus that lost its hard cases measures nothing."""
        assert len(cases) >= MIN_CASES

    def test_the_dataset_is_versioned(self) -> None:
        """Changed ground truth invalidates every score recorded against it."""
        payload = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1


class TestAccuracy:
    @pytest.mark.parametrize("metric", REPORTED_METRICS)
    def test_metric_meets_its_floor(self, cases: tuple[MetadataCase, ...], metric: str) -> None:
        report = score_dataset(cases)

        assert report.score_for(metric) >= FLOORS[metric], report.render()

    def test_every_reported_metric_has_a_floor(self) -> None:
        """A metric added without a floor would be measured and never gated."""
        assert set(FLOORS) == set(REPORTED_METRICS)

    def test_every_paper_is_fully_extracted_today(self, cases: tuple[MetadataCase, ...]) -> None:
        """Stated separately from the per-field floors: those permit one bad case
        among many once the corpus grows, and right now nothing is failing."""
        report = score_dataset(cases)

        assert all(not entry.failures for entry in report.scores), report.render()


class TestScoring:
    """The scorer has to be trustworthy before its scores mean anything."""

    def case(self, **expected: object) -> MetadataCase:
        return MetadataCase(id="synthetic", info={}, page_text="Nothing.", expected=dict(expected))

    def test_a_missing_field_scores_zero_rather_than_being_skipped(self) -> None:
        scored = score_case(
            self.case(title="A Real Title", authors=[], venue="", year=0),
        )

        assert scored["title"] == 0.0

    def test_absent_and_not_expected_counts_as_correct(self) -> None:
        """A paper that states no venue is extracted correctly by finding none."""
        scored = score_case(self.case(title="", authors=[], venue="", year=0))

        assert scored["venue"] == 1.0

    def test_typographic_differences_are_not_failures(self) -> None:
        """Extraction reproduces the PDF's ligatures and spacing; scoring those
        as mismatches would measure the typesetting."""
        case = MetadataCase(
            id="ligature",
            info={"/Title": "Deep  Learning—A  Review"},
            page_text="Body.",
            expected={"title": "Deep Learning - A Review", "authors": [], "venue": "", "year": 0},
        )

        assert score_case(case)["title"] == 1.0

    def test_authors_are_scored_by_overlap_not_all_or_nothing(self) -> None:
        """Missing one author of eight and inventing eight are different errors."""
        case = MetadataCase(
            id="partial",
            info={"/Author": "Ada Lovelace ; Alan Turing"},
            page_text="Body.",
            expected={
                "title": "",
                "authors": ["Ada Lovelace", "Alan Turing", "Grace Hopper"],
                "venue": "",
                "year": 0,
            },
        )

        scored = score_case(case)
        assert scored["author_precision"] == 1.0
        assert scored["author_recall"] == pytest.approx(2 / 3)
        assert 0.0 < scored["author_f1"] < 1.0

    def test_precision_and_recall_fail_independently(self) -> None:
        """An invented author is a loose rule; a missed one is an unrecognised
        layout. One number could not tell a reader which happened."""
        case = MetadataCase(
            id="invented",
            info={"/Author": "Ada Lovelace ; Grace Hopper"},
            page_text="Body.",
            expected={"title": "", "authors": ["Ada Lovelace"], "venue": "", "year": 0},
        )

        scored = score_case(case)
        assert scored["author_recall"] == 1.0
        assert scored["author_precision"] == 0.5

    def test_an_unknown_field_is_reported_rather_than_returning_zero(self) -> None:
        report = score_dataset(load_dataset())

        with pytest.raises(KeyError, match="abstract"):
            report.score_for("abstract")


class TestReport:
    def test_it_reads_as_the_report_it_is_meant_to_be(
        self, cases: tuple[MetadataCase, ...]
    ) -> None:
        rendered = score_dataset(cases).render()

        assert rendered.startswith("Metadata Evaluation")
        for label in ("Title Accuracy", "Author Precision", "Author Recall", "Author F1"):
            assert label in rendered

    def test_it_states_the_corpus_size(self, cases: tuple[MetadataCase, ...]) -> None:
        """100% over two papers means "nothing regressed", not "solved" -- which
        a reader cannot tell without the denominator."""
        assert f"{len(cases)} papers" in score_dataset(cases).render()

    def test_one_paper_is_not_pluralised(self) -> None:
        report = score_dataset(load_dataset()[:1])

        assert "1 paper" in report.render()
        assert "1 papers" not in report.render()

    def test_a_perfect_run_names_no_failures(self, cases: tuple[MetadataCase, ...]) -> None:
        assert "Failing cases" not in score_dataset(cases).render()

    def test_a_failure_names_the_case(self) -> None:
        """A score alone does not say which paper to open."""
        broken = MetadataCase(
            id="broken-paper",
            info={},
            page_text="Body only.",
            expected={"title": "A Title", "authors": [], "venue": "", "year": 0},
        )

        rendered = score_dataset([broken]).render()

        assert "Failing cases" in rendered
        assert "broken-paper" in rendered

    def test_partial_scores_keep_their_precision(self) -> None:
        broken = MetadataCase(
            id="half",
            info={"/Author": "Ada Lovelace ; Nobody Here"},
            page_text="Body.",
            expected={"title": "", "authors": ["Ada Lovelace"], "venue": "", "year": 0},
        )

        assert "50%" in score_dataset([broken]).render()


class TestEmptyDatasetIsAnError:
    def test_no_records_is_refused(self, tmp_path: Path) -> None:
        """Scoring nothing perfectly is the worst possible failure mode."""
        empty = tmp_path / "empty.json"
        empty.write_text(json.dumps({"schema_version": 1, "records": []}), encoding="utf-8")

        with pytest.raises(ValueError, match="no records"):
            load_dataset(empty)

    def test_a_missing_dataset_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_dataset(tmp_path / "absent.json")
