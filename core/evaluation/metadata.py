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
Authors are scored by F1 over the name set rather than exact match, because
missing one author of eight and inventing eight are not the same error.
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
    """How one field scored across the dataset."""

    field: str
    score: float
    """0.0-1.0. Exact (normalised) match for title, venue and year; mean F1 over
    the author sets."""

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
        raise KeyError(f"{field!r} is not scored; expected one of {SCORED_FIELDS}.")

    def render(self) -> str:
        """A table for a human, and for a test failure message."""
        lines = [f"metadata extraction over {self.cases} case(s)"]
        for entry in self.scores:
            failed = f"  failing: {', '.join(entry.failures)}" if entry.failures else ""
            lines.append(f"  {entry.field:<8} {entry.score:.2f}{failed}")
        return "\n".join(lines)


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
    """Score one paper, field by field."""
    extracted = case.extracted()
    return {
        "title": _score_text(extracted.title, case.expected.get("title")),
        "authors": _score_names(extracted.authors, case.expected.get("authors", [])),
        "venue": _score_text(extracted.venue, case.expected.get("venue")),
        "year": float(extracted.year == case.expected.get("year")),
    }


def score_dataset(cases: Sequence[MetadataCase]) -> BenchmarkReport:
    """Score every case and aggregate per field."""
    per_case = [(case.id, score_case(case)) for case in cases]
    scores = []
    for field in SCORED_FIELDS:
        values = [scored[field] for _, scored in per_case]
        failures = tuple(case_id for case_id, scored in per_case if scored[field] < 1.0)
        scores.append(
            FieldScore(
                field=field,
                score=sum(values) / len(values) if values else 0.0,
                failures=failures,
            )
        )
    return BenchmarkReport(cases=len(per_case), scores=tuple(scores))


def _score_text(extracted: str | None, expected: str | None) -> float:
    """Exact match after normalisation; both absent also counts as correct."""
    if not expected:
        return float(not extracted)
    if not extracted:
        return 0.0
    return float(_normalize(extracted) == _normalize(expected))


def _score_names(extracted: Sequence[str], expected: Sequence[str]) -> float:
    """F1 over the normalised name sets.

    Set-based rather than ordered: extraction reads a two-column author block in
    layout order, which is not always the printed order, and penalising that
    would measure column order rather than whether the authors were found.
    """
    if not expected:
        return float(not extracted)
    found = {_normalize(name) for name in extracted if name.strip()}
    wanted = {_normalize(name) for name in expected}
    if not found:
        return 0.0
    overlap = len(found & wanted)
    if not overlap:
        return 0.0
    precision = overlap / len(found)
    recall = overlap / len(wanted)
    return 2 * precision * recall / (precision + recall)
