"""Unit tests for :class:`HybridRetriever`.

Fusion is arithmetic over ranks, so most of these use a stub retriever with a
fixed result list -- that makes the expected RRF outcome calculable by hand
rather than an artefact of whatever dense and BM25 happened to return. One test
at the end wires the real dense and BM25 retrievers together to prove they
compose.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from core import registry
from core.chunking.chunk import Chunk, make_chunk_id
from core.parser.document import SectionKind
from core.retrieval.base import Retriever
from core.retrieval.bm25 import BM25Retriever
from core.retrieval.dense import DenseRetriever
from core.retrieval.hybrid import DEFAULT_RRF_K, HybridRetriever
from core.retrieval.vector_store import ChromaVectorStore
from core.retrieval.vector_store.base import SearchResult
from tests.fixtures.embedder import KeywordEmbedder

CHECKSUM = "a" * 64


def make_chunk(index: int, text: str, section: SectionKind = SectionKind.METHODOLOGY) -> Chunk:
    return Chunk(
        id=make_chunk_id(CHECKSUM, index),
        document_checksum=CHECKSUM,
        index=index,
        text=text,
        page_number=index + 1,
        section=section,
        section_title=section.value.title(),
    )


class StubRetriever(Retriever):
    """Returns a fixed ranking, recording the depth it was asked for."""

    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self._chunks = tuple(chunks)
        self.requested_k: int | None = None
        self.requested_filters: tuple[object, object] | None = None

    def retrieve(
        self,
        query: str,
        k: int = 10,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        self.requested_k = k
        self.requested_filters = (document_checksums, sections)
        # Descending placeholder scores; RRF must ignore their magnitude.
        return tuple(
            SearchResult(chunk=chunk, score=100.0 - i) for i, chunk in enumerate(self._chunks[:k])
        )


A, B, C, D = (make_chunk(i, f"chunk {i}") for i in range(4))


class TestConstruction:
    def test_resolves_by_config_name(self) -> None:
        assert registry.get("retrieval", "hybrid") is HybridRetriever

    def test_rejects_an_empty_retriever_list(self) -> None:
        with pytest.raises(ValueError, match="at least one retriever"):
            HybridRetriever([])

    @pytest.mark.parametrize("rrf_k", [0, -1])
    def test_rejects_non_positive_rrf_k(self, rrf_k: int) -> None:
        with pytest.raises(ValueError, match="rrf_k"):
            HybridRetriever([StubRetriever([])], rrf_k=rrf_k)

    @pytest.mark.parametrize("candidate_k", [0, -1])
    def test_rejects_non_positive_candidate_k(self, candidate_k: int) -> None:
        with pytest.raises(ValueError, match="candidate_k"):
            HybridRetriever([StubRetriever([])], candidate_k=candidate_k)


class TestFusion:
    def test_agreement_beats_a_single_strong_ranking(self) -> None:
        """The whole point: consistently high beats first-once-then-low.

        C is ranked 1st by one retriever and 3rd by the other; A is 2nd and 1st.
        A's sum is the larger, so a chunk both retrievers like outranks one that
        only a single retriever put on top.
        """
        results = HybridRetriever([StubRetriever([C, A, B]), StubRetriever([A, B, C])]).retrieve(
            "q", k=3
        )
        assert results[0].chunk.id == A.id

    def test_score_is_the_rrf_sum(self) -> None:
        first = StubRetriever([A])
        second = StubRetriever([A])
        result = HybridRetriever([first, second]).retrieve("q", k=1)[0]
        assert result.score == pytest.approx(2.0 / (DEFAULT_RRF_K + 1))

    def test_ignores_the_magnitude_of_input_scores(self) -> None:
        """RRF must use position only, or BM25's larger numbers would dominate."""
        modest = StubRetriever([A, B])
        huge = StubRetriever([A, B])
        baseline = HybridRetriever([modest, huge]).retrieve("q", k=2)

        class HugeScores(StubRetriever):
            def retrieve(
                self, query: str, k: int = 10, **kwargs: object
            ) -> tuple[SearchResult, ...]:
                return tuple(
                    SearchResult(chunk=chunk, score=1e9 - i)
                    for i, chunk in enumerate(self._chunks[:k])
                )

        inflated = HybridRetriever([StubRetriever([A, B]), HugeScores([A, B])]).retrieve("q", k=2)
        assert [r.chunk.id for r in baseline] == [r.chunk.id for r in inflated]
        assert [r.score for r in baseline] == pytest.approx([r.score for r in inflated])

    def test_deduplicates_chunks_across_retrievers(self) -> None:
        results = HybridRetriever([StubRetriever([A, B]), StubRetriever([A, B])]).retrieve("q", k=5)
        assert len(results) == 2

    def test_includes_chunks_only_one_retriever_found(self) -> None:
        results = HybridRetriever([StubRetriever([A]), StubRetriever([B])]).retrieve("q", k=5)
        assert {r.chunk.id for r in results} == {A.id, B.id}

    def test_scores_descend(self) -> None:
        results = HybridRetriever([StubRetriever([A, B, C]), StubRetriever([C, B, A])]).retrieve(
            "q", k=3
        )
        scores = [r.score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_respects_k(self) -> None:
        results = HybridRetriever([StubRetriever([A, B, C, D])]).retrieve("q", k=2)
        assert len(results) == 2

    def test_order_of_retrievers_does_not_matter(self) -> None:
        forward = HybridRetriever([StubRetriever([A, B]), StubRetriever([B, A])]).retrieve("q", k=2)
        reverse = HybridRetriever([StubRetriever([B, A]), StubRetriever([A, B])]).retrieve("q", k=2)
        assert {r.chunk.id for r in forward} == {r.chunk.id for r in reverse}

    def test_a_single_retriever_preserves_its_order(self) -> None:
        results = HybridRetriever([StubRetriever([A, B, C])]).retrieve("q", k=3)
        assert [r.chunk.id for r in results] == [A.id, B.id, C.id]


class TestCandidateDepth:
    def test_reads_deeper_than_k_before_fusing(self) -> None:
        """Fusing only the top k would discard the evidence RRF exists to use."""
        stub = StubRetriever([A, B, C, D])
        HybridRetriever([stub], candidate_k=50).retrieve("q", k=2)
        assert stub.requested_k == 50

    def test_never_reads_less_than_k(self) -> None:
        stub = StubRetriever([A, B, C, D])
        HybridRetriever([stub], candidate_k=2).retrieve("q", k=25)
        assert stub.requested_k == 25

    def test_passes_filters_through_unchanged(self) -> None:
        stub = StubRetriever([A])
        HybridRetriever([stub]).retrieve(
            "q", k=1, document_checksums=[CHECKSUM], sections=[SectionKind.RESULTS]
        )
        assert stub.requested_filters == ([CHECKSUM], [SectionKind.RESULTS])

    def test_rejects_non_positive_k(self) -> None:
        with pytest.raises(ValueError, match="k must be at least 1"):
            HybridRetriever([StubRetriever([A])]).retrieve("q", k=0)


class TestWithRealRetrievers:
    def test_dense_and_bm25_compose(self, tmp_path: Path) -> None:
        """The v1 configuration end to end, on a corpus where they disagree."""
        chunks = [
            make_chunk(0, "alpha methods"),
            make_chunk(1, "beta lexical BM25 scoring"),
            make_chunk(2, "gamma unrelated prose"),
        ]
        store = ChromaVectorStore(KeywordEmbedder(), persist_directory=str(tmp_path))
        store.add(chunks)

        hybrid = HybridRetriever([DenseRetriever(store), BM25Retriever(chunks)])
        results = hybrid.retrieve("alpha", k=3)

        assert len(results) > 0
        assert results[0].chunk.text == "alpha methods"
        assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)
