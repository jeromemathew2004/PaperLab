"""The retrieval benchmark: labelled query → relevant-chunk judgements.

Recall@K, Precision@K, MRR and nDCG are arithmetic over ground truth. Without a
labelled set they cannot be computed at all, and code that pretends otherwise is
worse than absent -- which is why ``PRD.md`` §8 makes the dataset a requirement
rather than a nicety, and why this module exists before the metrics do.

**Labels are graded, not binary.** nDCG needs a notion of "more relevant", and
the distinction is real: a chunk that directly answers a question and a chunk
that supplies useful background are not equally good retrievals, and a binary
label would score them the same.

**Chunk ids are stable, and that is load-bearing.** They derive from
``(document_checksum, index)`` (:func:`~core.chunking.chunk.make_chunk_id`), so
deleting a paper and re-ingesting the same file yields the same ids and the
labels survive. What does *not* survive is a change to the chunking
configuration: different sizes mean different indices mean the same id pointing
at different text. The dataset therefore records the chunker it was built
against, and :func:`load_benchmark` refuses a file that does not say.

**Versioned in the filename.** Changed ground truth invalidates every score
recorded against the old set, so a correction is a new version rather than an
edit -- the same rule the metadata benchmark follows.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_DATASET",
    "MAX_GRADE",
    "MIN_VALIDATED_FRACTION",
    "BenchmarkQuery",
    "CorpusPaper",
    "RelevanceLabel",
    "RetrievalBenchmark",
    "load_benchmark",
    "write_benchmark",
]

DEFAULT_DATASET = Path("benchmarks/retrieval/v1.json")

MAX_GRADE = 2
"""Grades run 0-2: 2 answers the question outright, 1 is genuinely useful
supporting context, 0 is not relevant. Three levels rather than five because a
labeller -- human or model -- cannot reliably tell a 4 from a 5, and a scale
nobody can apply consistently adds noise while looking like precision."""

MIN_VALIDATED_FRACTION = 0.2
"""``PRD.md`` §8: a fifth of the labels are checked by a human before the set is
treated as ground truth. Reported by :attr:`RetrievalBenchmark.validated_fraction`
rather than enforced at load, because a dataset mid-validation is a real state
worth being able to load and inspect."""


@dataclass(frozen=True, slots=True)
class RelevanceLabel:
    """One judged (query, chunk) pair."""

    chunk_id: str
    grade: int
    """0-:data:`MAX_GRADE`. Only grades above 0 are stored: an unlabelled chunk
    is already treated as irrelevant, so storing every zero would multiply the
    file size by the corpus size to say nothing."""


@dataclass(frozen=True, slots=True)
class BenchmarkQuery:
    """A question and the chunks that should be retrieved for it."""

    id: str
    text: str
    labels: tuple[RelevanceLabel, ...]
    source_chunk_id: str
    """The chunk the question was generated from. Kept so a reviewer can see what
    the question was written to be answerable by, and so a query whose source is
    not among its own top labels is easy to spot as suspicious."""

    paper_checksum: str
    validated: bool = False
    """Whether a human has checked this query and its labels."""

    notes: str = ""

    @property
    def relevant_chunk_ids(self) -> frozenset[str]:
        """Every chunk graded above 0."""
        return frozenset(label.chunk_id for label in self.labels if label.grade > 0)

    def grade_of(self, chunk_id: str) -> int:
        """The grade for ``chunk_id``, 0 when unlabelled."""
        for label in self.labels:
            if label.chunk_id == chunk_id:
                return label.grade
        return 0


@dataclass(frozen=True, slots=True)
class CorpusPaper:
    """A paper the benchmark was built over."""

    checksum: str
    title: str | None
    chunk_count: int


@dataclass(frozen=True, slots=True)
class RetrievalBenchmark:
    """A versioned labelled set, plus what it was built against."""

    schema_version: int
    chunking: dict[str, str]
    """The chunker configuration the chunk ids were produced by. Ids are indices
    into a chunking, so a dataset that does not record this cannot be checked for
    staleness -- and stale ids point at the wrong text rather than at nothing,
    which no error would surface."""

    papers: tuple[CorpusPaper, ...]
    queries: tuple[BenchmarkQuery, ...]
    description: str = ""

    @property
    def validated_fraction(self) -> float:
        """Share of queries a human has checked."""
        if not self.queries:
            return 0.0
        return sum(query.validated for query in self.queries) / len(self.queries)

    @property
    def label_count(self) -> int:
        return sum(len(query.labels) for query in self.queries)

    @property
    def chunk_count(self) -> int:
        return sum(paper.chunk_count for paper in self.papers)

    def missing_chunk_ids(self, known: Iterable[str]) -> frozenset[str]:
        """Labelled chunk ids that are not in ``known``.

        The staleness check worth running before scoring anything: a label
        pointing at a chunk the corpus no longer contains silently lowers recall
        for every strategy at once, which reads as "retrieval got worse" rather
        than as "the dataset is out of date".
        """
        available = frozenset(known)
        labelled = {label.chunk_id for query in self.queries for label in query.labels}
        return frozenset(labelled - available)

    def summary(self) -> str:
        """A short human-readable description of what this set contains."""
        return (
            f"{len(self.queries)} queries, {self.label_count} labels over "
            f"{len(self.papers)} papers ({self.chunk_count} chunks); "
            f"{self.validated_fraction:.0%} validated"
        )


def load_benchmark(path: Path | None = None) -> RetrievalBenchmark:
    """Read and validate a labelled set.

    Raises:
        FileNotFoundError: If the dataset is missing.
        ValueError: If it is empty, self-inconsistent, or does not record the
            chunking it was built against. Every one of these would otherwise
            produce metrics that look fine and mean nothing.
    """
    resolved = path or DEFAULT_DATASET
    payload = json.loads(resolved.read_text(encoding="utf-8"))

    chunking = payload.get("chunking")
    if not chunking:
        raise ValueError(
            f"{resolved} does not record the chunking configuration its chunk ids came "
            f"from, so staleness cannot be detected. See core.evaluation.benchmark."
        )

    queries = tuple(_query_from(record) for record in payload.get("queries", []))
    if not queries:
        raise ValueError(f"{resolved} contains no queries; an empty benchmark scores nothing.")

    identifiers = [query.id for query in queries]
    duplicates = {name for name in identifiers if identifiers.count(name) > 1}
    if duplicates:
        raise ValueError(f"{resolved} repeats query id(s): {', '.join(sorted(duplicates))}.")

    return RetrievalBenchmark(
        schema_version=int(payload.get("schema_version", 0)),
        chunking={str(key): str(value) for key, value in chunking.items()},
        papers=tuple(
            CorpusPaper(
                checksum=paper["checksum"],
                title=paper.get("title"),
                chunk_count=int(paper.get("chunk_count", 0)),
            )
            for paper in payload.get("papers", [])
        ),
        queries=queries,
        description=payload.get("description", ""),
    )


def _query_from(record: dict[str, Any]) -> BenchmarkQuery:
    """Build one query, rejecting anything that cannot be scored."""
    identifier = record["id"]
    labels = tuple(
        RelevanceLabel(chunk_id=label["chunk_id"], grade=int(label["grade"]))
        for label in record.get("labels", [])
    )
    for label in labels:
        if not 0 <= label.grade <= MAX_GRADE:
            raise ValueError(
                f"Query {identifier!r} grades {label.chunk_id!r} as {label.grade}; "
                f"grades run 0-{MAX_GRADE}."
            )
    chunk_ids = [label.chunk_id for label in labels]
    if len(chunk_ids) != len(set(chunk_ids)):
        raise ValueError(f"Query {identifier!r} labels the same chunk twice.")
    if not any(label.grade > 0 for label in labels):
        raise ValueError(
            f"Query {identifier!r} has no relevant chunk. A query nothing can answer "
            f"scores zero for every strategy and measures nothing."
        )
    if not record.get("text", "").strip():
        raise ValueError(f"Query {identifier!r} has no text.")
    return BenchmarkQuery(
        id=identifier,
        text=record["text"],
        labels=labels,
        source_chunk_id=record.get("source_chunk_id", ""),
        paper_checksum=record.get("paper_checksum", ""),
        validated=bool(record.get("validated", False)),
        notes=record.get("notes", ""),
    )


def write_benchmark(benchmark: RetrievalBenchmark, path: Path) -> None:
    """Serialise a labelled set, sorted so a regenerated file diffs cleanly."""
    payload = {
        "schema_version": benchmark.schema_version,
        "description": benchmark.description,
        "chunking": benchmark.chunking,
        "papers": [
            {"checksum": paper.checksum, "title": paper.title, "chunk_count": paper.chunk_count}
            for paper in benchmark.papers
        ],
        "queries": [_query_payload(query) for query in benchmark.queries],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _query_payload(query: BenchmarkQuery) -> dict[str, Any]:
    return {
        "id": query.id,
        "text": query.text,
        "paper_checksum": query.paper_checksum,
        "source_chunk_id": query.source_chunk_id,
        "validated": query.validated,
        "notes": query.notes,
        "labels": [
            {"chunk_id": label.chunk_id, "grade": label.grade}
            for label in sorted(query.labels, key=lambda item: (-item.grade, item.chunk_id))
        ],
    }


def sample_for_validation(
    queries: Sequence[BenchmarkQuery], fraction: float = MIN_VALIDATED_FRACTION
) -> tuple[BenchmarkQuery, ...]:
    """Pick which queries a human should check.

    Deterministic (every n-th, by sorted id) rather than random, so the sample is
    reproducible and a second reviewer checks the same set as the first.
    """
    if not queries:
        return ()
    ordered = sorted(queries, key=lambda query: query.id)
    wanted = max(1, round(len(ordered) * fraction))
    step = max(1, len(ordered) // wanted)
    return tuple(ordered[::step])[:wanted]
