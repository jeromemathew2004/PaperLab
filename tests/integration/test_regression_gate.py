"""Integration test for the offline CI regression gate's real embedding path.

Excluded from the default run (downloads ``bge-small`` weights on first use,
same as :mod:`tests.integration.test_embeddings`). What the unit tests in
:mod:`tests.unit.evaluation.test_regression_gate` cannot cover is the seam this
whole module exists for: that a corpus fixture written to disk, read back, and
embedded for real produces the same score as scoring the original chunks
directly -- proving the fixture format is a faithful stand-in for the live
corpus, not just a dataclass that happens to round-trip through JSON.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.chunking.chunk import Chunk
from core.evaluation.benchmark import BenchmarkQuery, RelevanceLabel, RetrievalBenchmark
from core.evaluation.regression_gate import (
    load_corpus_fixture,
    record_baseline,
    run_gate,
    write_corpus_fixture,
)
from core.parser.document import SectionKind

pytestmark = pytest.mark.integration

CHECKSUM = "c" * 64


def _chunk(index: int, text: str) -> Chunk:
    return Chunk(
        id=f"{CHECKSUM[:16]}-{index:04d}",
        document_checksum=CHECKSUM,
        index=index,
        text=text,
        page_number=1,
        section=SectionKind.METHODOLOGY,
        section_title="Methods",
    )


CORPUS = (
    _chunk(0, "The transformer's self-attention mechanism relates positions of a single sequence."),
    _chunk(1, "We baked the sourdough at 230 degrees for forty minutes until golden."),
    _chunk(2, "Gradient descent updates model weights in the direction that reduces the loss."),
)

BENCHMARK = RetrievalBenchmark(
    schema_version=1,
    chunking={"strategy": "recursive", "chunk_size": "1000", "chunk_overlap": "150"},
    papers=(),
    queries=(
        BenchmarkQuery(
            id="q0001",
            text="How does self-attention relate positions in a sequence?",
            labels=(RelevanceLabel(chunk_id=CORPUS[0].id, grade=2),),
            source_chunk_id=CORPUS[0].id,
            paper_checksum=CHECKSUM,
        ),
    ),
)


class TestRealEmbeddingPath:
    def test_a_freshly_recorded_baseline_gates_itself_as_passing(self) -> None:
        """The whole point of the gate: scoring the same corpus against the
        baseline just recorded from it must not itself report a regression."""
        baseline = record_baseline(corpus=CORPUS, benchmark=BENCHMARK, k=3)

        result = run_gate(corpus=CORPUS, benchmark=BENCHMARK, baseline=baseline)

        assert result.passed
        assert baseline.ndcg > 0.0

    def test_the_fixture_round_trip_scores_identically_to_the_live_corpus(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "corpus.json"
        write_corpus_fixture(CORPUS, path)
        rehydrated = load_corpus_fixture(path)

        direct = record_baseline(corpus=CORPUS, benchmark=BENCHMARK, k=3)
        from_fixture = record_baseline(corpus=rehydrated, benchmark=BENCHMARK, k=3)

        assert from_fixture.ndcg == pytest.approx(direct.ndcg)
