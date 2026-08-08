"""The CI evaluation-regression gate: has retrieval quality slipped since the baseline.

``implementation_plan.md`` Phase 2 and the commented-out ``evaluation-gate`` job
in ``.github/workflows/ci.yml`` describe running the labelled benchmark on every
PR. Taken literally that needs a live, indexed corpus -- but ``datasets/papers/*``
is git-ignored (no PDFs in the repo) and CI's PostgreSQL is an empty, per-run
service container, so there is nothing for a retriever to query. This module
exists to make the gate runnable anyway, by trading the live corpus for a
self-contained fixture, the same move :mod:`core.evaluation.metadata` already
made: ``benchmarks/retrieval/corpus_v1.json`` carries the corpus's chunk text
(built by ``rag benchmark export-corpus``), so :func:`run_gate` embeds and
indexes it in-process rather than reading Postgres or Chroma.

**Scope is retrieval only, one strategy, v1.** The original CI comment also
named ``--max-faithfulness-drop``. Faithfulness needs a live LLM call, which
in CI means a provider secret and real quota -- and this project hit rate-limit
walls on every provider tried while relabelling. Gating every PR on that risks
failing builds on quota exhaustion instead of real regressions, so it is left
out here; the offline fixture trick that makes retrieval scoring safe to run
unattended does not extend to it. The strategy gated is ``"dense"`` -- not
because it scores highest, but because it is ``AppSettings``'s actual default
(``core/services.py``): this gate protects what is shipped, not the most
interesting comparison.

Regenerating the fixture and the baseline are both deliberate, manual actions,
not something a test run does implicitly:

* ``rag benchmark export-corpus`` rebuilds ``corpus_v1.json`` from the live
  corpus -- needed when the labelled set grows to cover a paper the fixture
  does not yet have.
* ``python -m core.evaluation.regression_gate --record`` rebuilds
  ``benchmarks/baseline.json`` from the current fixture -- needed after a
  deliberate retrieval change that should become the new bar.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from core.chunking.chunk import Chunk
from core.embeddings.sentence_transformer import BgeSmallEmbedder
from core.evaluation.benchmark import DEFAULT_DATASET, RetrievalBenchmark, load_benchmark
from core.evaluation.metrics import DEFAULT_K, RetrievalReport, evaluate
from core.parser.document import SectionKind
from core.retrieval.dense import DenseRetriever
from core.retrieval.vector_store.chroma import ChromaVectorStore

__all__ = [
    "DEFAULT_BASELINE",
    "DEFAULT_CORPUS_FIXTURE",
    "DEFAULT_MAX_NDCG_DROP",
    "GATE_STRATEGY",
    "Baseline",
    "GateResult",
    "build_dense_retriever",
    "load_baseline",
    "load_corpus_fixture",
    "main",
    "record_baseline",
    "run_gate",
    "write_baseline",
    "write_corpus_fixture",
]

DEFAULT_BASELINE = Path("benchmarks/baseline.json")
DEFAULT_CORPUS_FIXTURE = Path("benchmarks/retrieval/corpus_v1.json")
DEFAULT_MAX_NDCG_DROP = 0.02
GATE_STRATEGY = "dense"
"""The retrieval strategy this gate protects. See the module docstring for why
it is ``dense`` specifically rather than every registered strategy."""


@dataclass(frozen=True, slots=True)
class Baseline:
    """A recorded score to compare a new run against."""

    strategy: str
    k: int
    ndcg: float
    recall: float
    precision: float
    mrr: float


@dataclass(frozen=True, slots=True)
class GateResult:
    """One gate run: what it scored, against what it was compared to."""

    report: RetrievalReport
    baseline: Baseline
    max_ndcg_drop: float

    @property
    def drop(self) -> float:
        """Positive when nDCG fell since the baseline; negative when it rose."""
        return self.baseline.ndcg - self.report.ndcg

    @property
    def passed(self) -> bool:
        return self.drop <= self.max_ndcg_drop

    def render(self) -> str:
        """The retrieval report, plus the verdict a CI log needs to explain a failure."""
        verdict = "PASS" if self.passed else "FAIL"
        return (
            f"{self.report.render()}\n\n"
            f"Baseline nDCG@{self.baseline.k}: {self.baseline.ndcg:.4f}\n"
            f"Drop:                  {self.drop:.4f} "
            f"(max allowed {self.max_ndcg_drop:.4f}) -- {verdict}"
        )


def load_corpus_fixture(path: Path) -> tuple[Chunk, ...]:
    """Read the self-contained corpus fixture. See the module docstring.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        Chunk(
            id=record["id"],
            document_checksum=record["document_checksum"],
            index=int(record["index"]),
            text=record["text"],
            page_number=int(record["page_number"]),
            section=SectionKind(record["section"]),
            section_title=record["section_title"],
        )
        for record in payload["chunks"]
    )


def write_corpus_fixture(chunks: Sequence[Chunk], path: Path) -> None:
    """Serialise a corpus to the fixture format, sorted so a rebuild diffs cleanly."""
    payload = {
        "schema_version": 1,
        "chunks": [
            {
                "id": chunk.id,
                "document_checksum": chunk.document_checksum,
                "index": chunk.index,
                "text": chunk.text,
                "page_number": chunk.page_number,
                "section": chunk.section.value,
                "section_title": chunk.section_title,
            }
            for chunk in sorted(chunks, key=lambda chunk: chunk.id)
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_baseline(path: Path) -> Baseline:
    """Read a recorded baseline.

    Raises:
        FileNotFoundError: If ``path`` does not exist -- the gate has nothing
            to compare against yet; run with ``--record`` first.
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    return Baseline(
        strategy=payload["strategy"],
        k=int(payload["k"]),
        ndcg=float(payload["ndcg"]),
        recall=float(payload["recall"]),
        precision=float(payload["precision"]),
        mrr=float(payload["mrr"]),
    )


def write_baseline(baseline: Baseline, path: Path) -> None:
    """Serialise a baseline, so a deliberate improvement can be recorded as the new bar."""
    payload = {
        "strategy": baseline.strategy,
        "k": baseline.k,
        "ndcg": baseline.ndcg,
        "recall": baseline.recall,
        "precision": baseline.precision,
        "mrr": baseline.mrr,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def build_dense_retriever(chunks: Sequence[Chunk]) -> DenseRetriever:
    """Embed ``chunks`` with the shipped default model and index them in memory.

    Downloads ``bge-small`` weights on first use (~130MB) -- acceptable for a
    dedicated CI job (``needs: quality``), not for the default unit-test run.
    """
    embedder = BgeSmallEmbedder()
    vector_store = ChromaVectorStore(embedder)
    vector_store.add(chunks)
    return DenseRetriever(vector_store)


def run_gate(
    *,
    corpus: Sequence[Chunk],
    benchmark: RetrievalBenchmark,
    baseline: Baseline,
    max_ndcg_drop: float = DEFAULT_MAX_NDCG_DROP,
) -> GateResult:
    """Score ``corpus`` against ``benchmark`` and compare to ``baseline``.

    Raises:
        ValueError: If ``corpus`` is missing a chunk ``benchmark`` labels --
            a stale fixture, not a real regression, and scoring through it
            would silently lower every metric instead of raising.
    """
    missing = benchmark.missing_chunk_ids(chunk.id for chunk in corpus)
    if missing:
        raise ValueError(
            f"{len(missing)} labelled chunk id(s) are not in the corpus fixture. "
            f"Regenerate it with `rag benchmark export-corpus`."
        )
    retriever = build_dense_retriever(corpus)
    report = evaluate(retriever, benchmark, strategy=baseline.strategy, k=baseline.k)
    return GateResult(report=report, baseline=baseline, max_ndcg_drop=max_ndcg_drop)


def record_baseline(
    *,
    corpus: Sequence[Chunk],
    benchmark: RetrievalBenchmark,
    strategy: str = GATE_STRATEGY,
    k: int = DEFAULT_K,
) -> Baseline:
    """Score ``corpus`` and turn the result into a new baseline to write out."""
    retriever = build_dense_retriever(corpus)
    report = evaluate(retriever, benchmark, strategy=strategy, k=k)
    return Baseline(
        strategy=strategy,
        k=report.k,
        ndcg=report.ndcg,
        recall=report.recall,
        precision=report.precision,
        mrr=report.mrr,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: ``python -m core.evaluation.regression_gate``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_FIXTURE)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--max-ndcg-drop", type=float, default=DEFAULT_MAX_NDCG_DROP)
    parser.add_argument("--k", type=int, default=DEFAULT_K, help="Only used with --record.")
    parser.add_argument(
        "--record",
        action="store_true",
        help="Write a new baseline from the current fixture instead of gating against the old one.",
    )
    args = parser.parse_args(argv)

    corpus = load_corpus_fixture(args.corpus)
    benchmark = load_benchmark(args.dataset)

    if args.record:
        baseline = record_baseline(corpus=corpus, benchmark=benchmark, k=args.k)
        write_baseline(baseline, args.baseline)
        print(f"Recorded {args.baseline}: nDCG@{baseline.k}={baseline.ndcg:.4f}")
        return 0

    baseline = load_baseline(args.baseline)
    result = run_gate(
        corpus=corpus,
        benchmark=benchmark,
        baseline=baseline,
        max_ndcg_drop=args.max_ndcg_drop,
    )
    print(result.render())
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
