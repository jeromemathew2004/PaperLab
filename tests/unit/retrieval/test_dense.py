"""Unit tests for :class:`DenseRetriever`.

Runs against a real in-memory ChromaDB with the deterministic
:class:`~tests.fixtures.embedder.KeywordEmbedder`, so rankings are exact rather
than approximate. The retriever is thin, so what these pin is that it is thin --
that filters, ``k``, and ordering reach the store unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from core import registry
from core.chunking.chunk import Chunk, make_chunk_id
from core.parser.document import SectionKind
from core.retrieval import DenseRetriever, Retriever
from core.retrieval.vector_store import ChromaVectorStore
from tests.fixtures.embedder import KeywordEmbedder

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
        make_chunk(CHECKSUM_A, 0, "alpha methods", SectionKind.METHODOLOGY),
        make_chunk(CHECKSUM_A, 1, "beta results", SectionKind.RESULTS),
        make_chunk(CHECKSUM_B, 0, "gamma discussion", SectionKind.DISCUSSION),
    ]


@pytest.fixture
def retriever(tmp_path: Path, corpus: Sequence[Chunk]) -> DenseRetriever:
    store = ChromaVectorStore(KeywordEmbedder(), persist_directory=str(tmp_path))
    store.add(corpus)
    return DenseRetriever(store)


class TestRegistration:
    def test_resolves_by_config_name(self) -> None:
        assert registry.get("retrieval", "dense") is DenseRetriever

    def test_implements_the_interface(self, retriever: DenseRetriever) -> None:
        assert isinstance(retriever, Retriever)


class TestRetrieve:
    def test_ranks_the_matching_chunk_first(self, retriever: DenseRetriever) -> None:
        assert retriever.retrieve("beta", k=3)[0].chunk.text == "beta results"

    def test_scores_descend(self, retriever: DenseRetriever) -> None:
        scores = [r.score for r in retriever.retrieve("alpha", k=3)]
        assert scores == sorted(scores, reverse=True)

    def test_respects_k(self, retriever: DenseRetriever) -> None:
        assert len(retriever.retrieve("alpha", k=2)) == 2

    def test_returns_fewer_than_k_when_corpus_is_smaller(self, retriever: DenseRetriever) -> None:
        assert len(retriever.retrieve("alpha", k=50)) == 3

    def test_filters_by_document(self, retriever: DenseRetriever) -> None:
        results = retriever.retrieve("alpha", k=5, document_checksums=[CHECKSUM_B])
        assert {r.chunk.document_checksum for r in results} == {CHECKSUM_B}

    def test_filters_by_section(self, retriever: DenseRetriever) -> None:
        results = retriever.retrieve("alpha", k=5, sections=[SectionKind.RESULTS])
        assert [r.chunk.section for r in results] == [SectionKind.RESULTS]

    @pytest.mark.parametrize("query", ["", "   "])
    def test_rejects_empty_query(self, retriever: DenseRetriever, query: str) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            retriever.retrieve(query)

    @pytest.mark.parametrize("k", [0, -1])
    def test_rejects_non_positive_k(self, retriever: DenseRetriever, k: int) -> None:
        with pytest.raises(ValueError, match="k must be at least 1"):
            retriever.retrieve("alpha", k=k)

    def test_exposes_its_vector_store(self, retriever: DenseRetriever) -> None:
        """Hybrid retrieval shares one store rather than opening a second."""
        assert retriever.vector_store.collection_name == "fake::v1"
