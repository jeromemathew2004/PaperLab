"""Scoring bibliographic extraction against transcribed ground truth.

**Why metadata gets a benchmark of its own.** Extraction is a pile of
heuristics over text whose layout no standard governs, and two of them were
silently wrong for days: a paper's title came out empty because a permission
notice sat above it, and its year came out as a dataset name from the abstract.
Neither was caught by a full unit suite, because the suite was built from
invented page text and nobody invents a publisher's permission notice. The only
defence is ground truth taken from real papers, scored the same way every time.

**The dataset carries inputs, not PDFs.** ``datasets/papers/`` is git-ignored
and licence-restricted, so a benchmark depending on it would not run in CI or on
a fresh checkout. Each record instead carries exactly what
:func:`~core.parser.metadata.extract_metadata` consumes -- the PDF information
dictionary and page one's text, as ``pypdf`` produced them -- which makes the
benchmark offline, deterministic, and honest about the real input.

**Scores are per field, and reported rather than averaged into one number.**
Title, authors, venue and year fail independently and for unrelated reasons; a
single accuracy figure would let a venue regression hide behind a title fix.
Authors yield three numbers rather than one, because recall ("did we find them")
and precision ("did we invent any") have unrelated causes and unrelated fixes.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.parser.document import Page, PaperMetadata
from core.parser.metadata import extract_metadata

__all__ = [
    "DEFAULT_DATASET",
    "REPORTED_METRICS",
    "SCORED_FIELDS",
    "BenchmarkReport",
    "FieldScore",
    "MetadataCase",
    "load_dataset",
    "score_case",
    "score_dataset",
]

DEFAULT_DATASET = Path("benchmarks/metadata/v1.json")
"""The versioned dataset. Versioned in the filename because a changed ground
truth invalidates every score recorded against the old one, and a benchmark you
cannot compare across time is not a benchmark."""

SCORED_FIELDS = ("title", "authors", "venue", "year")
"""The ground-truth keys every dataset record must supply."""

REPORTED_METRICS = ("title", "author_precision", "author_recall", "author_f1", "venue", "year")
"""What a report scores, which is not the same list.

Authors yield three numbers from one ground-truth field, and they answer
different questions: recall is "did we find the authors", precision is "did we
invent any", and F1 is the single number to gate on. Reporting only F1 hides
which of the two failed, and the fixes are unrelated -- a missed author is a
layout the scanner does not recognise, an invented one is a rule that is too
loose.
"""

_LABELS = {
    "title": "Title Accuracy",
    "author_precision": "Author Precision",
    "author_recall": "Author Recall",
    "author_f1": "Author F1",
    "venue": "Venue Accuracy",
    "year": "Year Accuracy",
}
_LEADER_WIDTH = 22

_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


def _normalize(value: str) -> str:
    """Fold case, accents, punctuation and spacing before comparing.

    Extraction reproduces what the PDF contains, and PDFs contain ligatures,
    non-breaking spaces and inconsistent hyphenation. Scoring those as mismatches
    would measure the typesetting rather than the extraction.
    """
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _WHITESPACE.sub(" ", _PUNCTUATION.sub(" ", stripped.casefold())).strip()


@dataclass(frozen=True, slots=True)
class MetadataCase:
    """One paper's inputs and the answers a careful reader would give."""

    id: str
    info: dict[str, str]
    page_text: str
    expected: dict[str, Any]
    notes: str = ""

    def extracted(self) -> PaperMetadata:
        """Run the real extractor over this case's recorded inputs."""
        return extract_metadata(self.info, [Page(number=1, text=self.page_text)])


@dataclass(frozen=True, slots=True)
class FieldScore:
    """How one metric scored across the dataset."""

    field: str
    score: float
    """0.0-1.0, meaned over the cases. Exact (normalised) match for title, venue
    and year; set precision, recall and F1 for the three author metrics."""

    failures: tuple[str, ...] = ()
    """Case ids that did not score a perfect 1.0, so a report names what to look
    at rather than only how bad things are."""


@dataclass(frozen=True, slots=True)
class BenchmarkReport:
    """Per-field scores over a whole dataset."""

    cases: int
    scores: tuple[FieldScore, ...]

    def score_for(self, field: str) -> float:
        for entry in self.scores:
            if entry.field == field:
                return entry.score
        raise KeyError(f"{field!r} is not scored; expected one of {REPORTED_METRICS}.")

    def render(self) -> str:
        """The report, for a human and for a failing test's message.

        Grouped so the three author numbers read together, and carrying the
        corpus size: an accuracy is not interpretable without knowing how many
        papers produced it, and 100% over two papers means "nothing regressed"
        rather than "solved".
        """
        lines = ["Metadata Evaluation", ""]
        for group in (("title",), ("author_precision", "author_recall", "author_f1"), ("venue",)):
            lines.extend(self._row(metric) for metric in group)
            lines.append("")
        lines.append(self._row("year"))
        lines.append("")
        lines.append(_leader("Corpus Size", f"{self.cases} paper{'s' if self.cases != 1 else ''}"))

        failing = [entry for entry in self.scores if entry.failures]
        if failing:
            lines.append("")
            lines.append("Failing cases")
            for entry in failing:
                lines.append(f"  {_LABELS[entry.field]}: {', '.join(entry.failures)}")
        return "\n".join(lines)

    def _row(self, metric: str) -> str:
        return _leader(_LABELS[metric], _percent(self.score_for(metric)))


def load_dataset(path: Path | None = None) -> tuple[MetadataCase, ...]:
    """Read the ground-truth dataset.

    Raises:
        FileNotFoundError: If the dataset is missing, rather than reporting a
            perfect score over zero cases -- which is what an empty benchmark
            would otherwise do.
        ValueError: If the dataset has no records, for the same reason.
    """
    resolved = path or DEFAULT_DATASET
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    records = payload.get("records", [])
    if not records:
        raise ValueError(f"{resolved} contains no records; an empty benchmark scores nothing.")
    return tuple(
        MetadataCase(
            id=record["id"],
            info=record.get("info", {}),
            page_text=record["page_text"],
            expected=record["expected"],
            notes=record.get("notes", ""),
        )
        for record in records
    )


def score_case(case: MetadataCase) -> dict[str, float]:
    """Score one paper, metric by metric."""
    extracted = case.extracted()
    precision, recall, f1 = _score_names(extracted.authors, case.expected.get("authors", []))
    return {
        "title": _score_text(extracted.title, case.expected.get("title")),
        "author_precision": precision,
        "author_recall": recall,
        "author_f1": f1,
        "venue": _score_text(extracted.venue, case.expected.get("venue")),
        "year": float(extracted.year == case.expected.get("year")),
    }


def score_dataset(cases: Sequence[MetadataCase]) -> BenchmarkReport:
    """Score every case and aggregate per metric."""
    per_case = [(case.id, score_case(case)) for case in cases]
    scores = []
    for metric in REPORTED_METRICS:
        values = [scored[metric] for _, scored in per_case]
        failures = tuple(case_id for case_id, scored in per_case if scored[metric] < 1.0)
        scores.append(
            FieldScore(
                field=metric,
                score=sum(values) / len(values) if values else 0.0,
                failures=failures,
            )
        )
    return BenchmarkReport(cases=len(per_case), scores=tuple(scores))


def _leader(label: str, value: str) -> str:
    """``Title Accuracy........100%`` -- label, dot leader, value."""
    return f"{label}{'.' * max(1, _LEADER_WIDTH - len(label))}{value}"


def _percent(value: float) -> str:
    """A percentage without trailing noise: ``100%``, ``87.5%``."""
    percentage = value * 100
    rendered = f"{percentage:.1f}".removesuffix(".0")
    return f"{rendered}%"


def _score_text(extracted: str | None, expected: str | None) -> float:
    """Exact match after normalisation; both absent also counts as correct."""
    if not expected:
        return float(not extracted)
    if not extracted:
        return 0.0
    return float(_normalize(extracted) == _normalize(expected))


def _score_names(extracted: Sequence[str], expected: Sequence[str]) -> tuple[float, float, float]:
    """Precision, recall and F1 over the normalised name sets.

    Set-based rather than ordered: extraction reads a two-column author block in
    layout order, which is not always the printed order, and penalising that
    would measure column order rather than whether the authors were found.

    All three are returned because they fail for unrelated reasons and have
    unrelated fixes: low recall is a layout the scanner does not recognise, low
    precision is a rule loose enough to admit an affiliation.
    """
    found = {_normalize(name) for name in extracted if name.strip()}
    wanted = {_normalize(name) for name in expected}
    if not wanted:
        # Nothing to find. Finding nothing is exactly right; finding anything is
        # entirely false positives.
        perfect = float(not found)
        return perfect, perfect, perfect
    if not found:
        return 0.0, 0.0, 0.0
    overlap = len(found & wanted)
    if not overlap:
        return 0.0, 0.0, 0.0
    precision = overlap / len(found)
    recall = overlap / len(wanted)
    return precision, recall, 2 * precision * recall / (precision + recall)
