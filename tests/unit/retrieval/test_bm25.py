"""Unit tests for :class:`BM25Retriever`.

Real ``bm25s``, no fakes -- it is a fast in-process library, so faking it would
only test the fake. The corpus uses distinct vocabulary per chunk so that which
chunk *should* win is unambiguous.
"""

from __future__ import annotations

import pytest

from core import registry
from core.chunking.chunk import Chunk, make_chunk_id
from core.parser.document import SectionKind
from core.retrieval.base import Retriever
from core.retrieval.bm25 import BM25Retriever

CHECKSUM_A = "a" * 64
CHECKSUM_B = "b" * 64


def make_chunk(
    checksum: str, index: int, text: str, section: SectionKind = SectionKind.METHODOLOGY
) -> Chunk:
    return Chunk(
        id=make_chunk_id(checksum, index),
        document_checksum=checksum,
        index=index,
        text=text,
        page_number=index + 1,
        section=section,
        section_title=section.value.title(),
    )


@pytest.fixture
def corpus() -> list[Chunk]:
    return [
        make_chunk(CHECKSUM_A, 0, "transformer architecture relies on attention"),
        make_chunk(CHECKSUM_A, 1, "lexical ranking with BM25 scoring", SectionKind.RESULTS),
        make_chunk(CHECKSUM_B, 0, "convolutional networks classify images", SectionKind.DISCUSSION),
    ]


@pytest.fixture
def retriever(corpus: list[Chunk]) -> BM25Retriever:
    return BM25Retriever(corpus)


class TestRegistration:
    def test_resolves_by_config_name(self) -> None:
        assert registry.get("retrieval", "bm25") is BM25Retriever

    def test_implements_the_interface(self, retriever: BM25Retriever) -> None:
        assert isinstance(retriever, Retriever)


class TestRetrieve:
    def test_matches_on_exact_terms(self, retriever: BM25Retriever) -> None:
        """The property dense retrieval is weaker at: an exact term wins."""
        assert retriever.retrieve("BM25", k=3)[0].chunk.text == "lexical ranking with BM25 scoring"

    def test_scores_descend(self, retriever: BM25Retriever) -> None:
        results = retriever.retrieve("attention transformer architecture", k=3)
        scores = [r.score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_scores_are_positive(self, retriever: BM25Retriever) -> None:
        assert all(r.score > 0 for r in retriever.retrieve("attention", k=3))

    def test_respects_k(self, retriever: BM25Retriever) -> None:
        assert len(retriever.retrieve("attention transformer images BM25", k=2)) <= 2

    def test_drops_zero_score_chunks(self, retriever: BM25Retriever) -> None:
        """A chunk sharing no query term is not a weak match; it is no match."""
        results = retriever.retrieve("attention", k=3)
        assert len(results) == 1
        assert "attention" in results[0].chunk.text

    def test_unmatched_query_returns_nothing(self, retriever: BM25Retriever) -> None:
        assert retriever.retrieve("supercalifragilistic", k=3) == ()

    @pytest.mark.parametrize("query", ["", "   "])
    def test_rejects_empty_query(self, retriever: BM25Retriever, query: str) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            retriever.retrieve(query)

    @pytest.mark.parametrize("k", [0, -1])
    def test_rejects_non_positive_k(self, retriever: BM25Retriever, k: int) -> None:
        with pytest.raises(ValueError, match="k must be at least 1"):
            retriever.retrieve("attention", k=k)


class TestFiltering:
    def test_by_document(self, retriever: BM25Retriever) -> None:
        results = retriever.retrieve("images networks", k=5, document_checksums=[CHECKSUM_A])
        assert results == (), "the only match belongs to the excluded paper"

    def test_by_section(self, retriever: BM25Retriever) -> None:
        results = retriever.retrieve("BM25 lexical", k=5, sections=[SectionKind.RESULTS])
        assert [r.chunk.section for r in results] == [SectionKind.RESULTS]

    def test_filters_combine(self, retriever: BM25Retriever) -> None:
        results = retriever.retrieve(
            "BM25", k=5, document_checksums=[CHECKSUM_B], sections=[SectionKind.RESULTS]
        )
        assert results == ()

    @pytest.mark.parametrize("empty", [[], ()])
    def test_empty_filter_means_no_restriction(
        self, retriever: BM25Retriever, empty: list[str]
    ) -> None:
        assert len(retriever.retrieve("attention", k=5, document_checksums=empty)) == 1

    def test_k_counts_results_after_filtering(self, corpus: list[Chunk]) -> None:
        """Filtering via a weight mask, not post-hoc, so k is not silently eroded."""
        padded = corpus + [
            make_chunk(CHECKSUM_A, i, "attention attention attention", SectionKind.RESULTS)
            for i in range(2, 6)
        ]
        results = BM25Retriever(padded).retrieve("attention", k=3, sections=[SectionKind.RESULTS])
        assert len(results) == 3
        assert all(r.chunk.section is SectionKind.RESULTS for r in results)


class TestEmptyCorpus:
    def test_indexes_nothing_without_error(self) -> None:
        """Nothing ingested yet is a normal state, not a failure."""
        retriever = BM25Retriever([])
        assert retriever.corpus_size == 0
        assert retriever.retrieve("anything") == ()
