"""Unit tests for the cross-encoder reranker.

None of these download weights. The single seam
:func:`core.reranking.cross_encoder._load_cross_encoder` is replaced with a
fake, which lets the tests assert on what is easy to get silently wrong and
invisible from a reordered list: that the retrieval score is genuinely replaced
rather than blended, that chunks survive the round trip untouched, that ties
defer to the retriever, and that reranking nothing does not cost a model load.

The fake's ``rank`` mirrors the contract of the real
``CrossEncoder.rank`` -- score every document, stable-sort descending, truncate
to ``top_k``, report positions as ``corpus_id`` -- so these tests exercise this
module's wrapping of it rather than a different algorithm. Tests against the
real checkpoint live in ``tests/integration/test_reranking.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from core import registry
from core.chunking.chunk import Chunk, make_chunk_id
from core.parser.document import SectionKind
from core.reranking import (
    BGE_RERANKER_V2_M3,
    BgeRerankerV2M3,
    CrossEncoderReranker,
    Reranker,
)
from core.reranking import cross_encoder as ce_module
from core.retrieval.dense import DenseRetriever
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


def candidates(*texts: str, score: float = 1.0) -> tuple[SearchResult, ...]:
    """Build a retriever-shaped shortlist with uniform placeholder scores."""
    return tuple(
        SearchResult(chunk=make_chunk(i, text), score=score) for i, text in enumerate(texts)
    )


class FakeCrossEncoder:
    """Stands in for a loaded checkpoint, scoring from a lookup table.

    Scores are numpy scalars, as the real library returns, so the conversion to
    plain floats is actually exercised.
    """

    def __init__(self, scores: dict[str, float] | None = None) -> None:
        self.scores = scores or {}
        self.calls: list[tuple[str, list[str], dict[str, Any]]] = []

    def rank(self, query: str, documents: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        self.calls.append((query, list(documents), kwargs))
        ranked: list[dict[str, Any]] = [
            {"corpus_id": i, "score": np.float32(self.scores.get(document, 0.0))}
            for i, document in enumerate(documents)
        ]
        ranked = sorted(ranked, key=lambda item: item["score"], reverse=True)
        return ranked[: kwargs.get("top_k")]


class FakeLoader:
    """Replacement for ``_load_cross_encoder`` that counts loads."""

    def __init__(self, scores: dict[str, float] | None = None) -> None:
        self.load_count = 0
        self.model_ids: list[str] = []
        self.devices: list[str | None] = []
        self.model = FakeCrossEncoder(scores)

    def __call__(self, model_id: str, device: str | None) -> FakeCrossEncoder:
        self.load_count += 1
        self.model_ids.append(model_id)
        self.devices.append(device)
        return self.model


@pytest.fixture
def loader(monkeypatch: pytest.MonkeyPatch) -> FakeLoader:
    """Intercept weight loading with an all-zero-scoring model."""
    fake = FakeLoader()
    monkeypatch.setattr(ce_module, "_load_cross_encoder", fake)
    return fake


@pytest.fixture
def scoring(monkeypatch: pytest.MonkeyPatch) -> FakeLoader:
    """A model that ranks ``best`` > ``middling`` > ``worst``."""
    fake = FakeLoader({"best": 9.0, "middling": 5.0, "worst": 1.0})
    monkeypatch.setattr(ce_module, "_load_cross_encoder", fake)
    return fake


class TestRegistration:
    def test_the_mvp_reranker_is_registered(self) -> None:
        assert registry.available("reranking") == ["bge-reranker-v2-m3"]

    def test_config_name_resolves_to_the_default_model(self) -> None:
        """The name the README's example pipeline config already uses."""
        assert registry.get("reranking", "bge-reranker-v2-m3") is BgeRerankerV2M3

    def test_registered_class_constructs_without_arguments(self) -> None:
        """The pipeline builder resolves a class and instantiates it as-is."""
        reranker = registry.get("reranking", "bge-reranker-v2-m3")()
        assert isinstance(reranker, Reranker)

    def test_unknown_name_lists_the_valid_options(self) -> None:
        with pytest.raises(registry.RegistryError, match="bge-reranker-v2-m3"):
            registry.get("reranking", "jina-reranker")


class TestIdentity:
    def test_default_checkpoint_is_the_apache_licensed_one(self) -> None:
        """ADR-0004: the Jina reranker is CC-BY-NC-4.0 and cannot be the default."""
        assert BgeRerankerV2M3().model_id == BGE_RERANKER_V2_M3 == "BAAI/bge-reranker-v2-m3"

    def test_the_wrapper_accepts_any_checkpoint(self) -> None:
        assert CrossEncoderReranker("some/other-reranker").model_id == "some/other-reranker"


class TestLazyLoading:
    def test_construction_loads_nothing(self, loader: FakeLoader) -> None:
        BgeRerankerV2M3()
        assert loader.load_count == 0

    def test_first_rerank_triggers_the_load(self, loader: FakeLoader) -> None:
        reranker = BgeRerankerV2M3()
        assert not reranker.is_loaded
        reranker.rerank("a query", candidates("some text"))
        assert reranker.is_loaded
        assert loader.load_count == 1

    def test_model_is_loaded_once_across_many_calls(self, loader: FakeLoader) -> None:
        reranker = BgeRerankerV2M3()
        for _ in range(3):
            reranker.rerank("a query", candidates("some text"))
        assert loader.load_count == 1

    def test_explicit_load_is_idempotent(self, loader: FakeLoader) -> None:
        reranker = BgeRerankerV2M3()
        reranker.load()
        reranker.load()
        assert loader.load_count == 1

    def test_empty_candidate_list_short_circuits_before_loading(self, loader: FakeLoader) -> None:
        """A query whose retriever found nothing must not pay for the weights."""
        assert BgeRerankerV2M3().rerank("a query", []) == ()
        assert loader.load_count == 0

    def test_checkpoint_id_and_device_reach_the_loader(self, loader: FakeLoader) -> None:
        BgeRerankerV2M3(device="cpu").load()
        assert loader.model_ids == [BGE_RERANKER_V2_M3]
        assert loader.devices == ["cpu"]

    def test_device_defaults_to_the_library_choice(self, loader: FakeLoader) -> None:
        BgeRerankerV2M3().load()
        assert loader.devices == [None]


class TestReranking:
    def test_reorders_against_the_retrieval_order(self, scoring: FakeLoader) -> None:
        """The whole point: the retriever's ranking is a hypothesis, not the answer."""
        shortlist = candidates("worst", "middling", "best")
        results = BgeRerankerV2M3().rerank("a query", shortlist)
        assert [r.chunk.text for r in results] == ["best", "middling", "worst"]

    def test_retrieval_score_is_replaced_not_blended(self, scoring: FakeLoader) -> None:
        """Mixing the two scales would be the same mistake RRF exists to avoid."""
        shortlist = (SearchResult(chunk=make_chunk(0, "best"), score=0.42),)
        (result,) = BgeRerankerV2M3().rerank("a query", shortlist)
        assert result.score == pytest.approx(9.0)

    def test_score_is_a_plain_float(self, scoring: FakeLoader) -> None:
        """A numpy scalar survives arithmetic but not JSON serialization."""
        (result,) = BgeRerankerV2M3().rerank("a query", candidates("best"))
        assert type(result.score) is float

    def test_chunks_are_carried_through_untouched(self, scoring: FakeLoader) -> None:
        shortlist = candidates("best", "worst")
        results = BgeRerankerV2M3().rerank("a query", shortlist)
        assert results[0].chunk is shortlist[0].chunk
        assert results[1].chunk is shortlist[1].chunk

    def test_truncates_to_top_n(self, scoring: FakeLoader) -> None:
        results = BgeRerankerV2M3().rerank("a query", candidates("worst", "middling", "best"), 2)
        assert [r.chunk.text for r in results] == ["best", "middling"]

    def test_top_n_larger_than_the_shortlist_returns_all_of_it(self, scoring: FakeLoader) -> None:
        results = BgeRerankerV2M3().rerank("a query", candidates("best", "worst"), 50)
        assert len(results) == 2

    def test_scores_descend(self, scoring: FakeLoader) -> None:
        results = BgeRerankerV2M3().rerank("a query", candidates("middling", "best", "worst"))
        scores = [r.score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_ties_preserve_the_retriever_order(self, loader: FakeLoader) -> None:
        """A reranker that cannot separate two chunks defers to retrieval rather
        than reshuffling them -- otherwise identical runs could differ."""
        shortlist = candidates("first", "second", "third")
        results = BgeRerankerV2M3().rerank("a query", shortlist)
        assert [r.chunk.text for r in results] == ["first", "second", "third"]

    def test_default_top_n_is_shallower_than_retrieval(self, scoring: FakeLoader) -> None:
        """Reranked chunks go into a generation prompt, where length costs."""
        results = BgeRerankerV2M3().rerank("a query", candidates(*[f"c{i}" for i in range(20)]))
        assert len(results) == 5


class TestModelInvocation:
    def test_query_reaches_the_model_unmodified(self, loader: FakeLoader) -> None:
        """Cross-encoders take raw pairs -- no instruction prefix, unlike the embedders."""
        BgeRerankerV2M3().rerank("  How does attention scale?  ", candidates("text"))
        query, _, _ = loader.model.calls[0]
        assert query == "  How does attention scale?  "

    def test_only_chunk_text_is_scored(self, loader: FakeLoader) -> None:
        BgeRerankerV2M3().rerank("a query", candidates("alpha", "beta"))
        _, documents, _ = loader.model.calls[0]
        assert documents == ["alpha", "beta"]

    def test_top_n_is_pushed_down_to_the_model(self, loader: FakeLoader) -> None:
        """Truncating in the library avoids building results we would discard."""
        BgeRerankerV2M3().rerank("a query", candidates("a", "b", "c"), 2)
        _, _, kwargs = loader.model.calls[0]
        assert kwargs["top_k"] == 2

    def test_batch_size_reaches_the_model(self, loader: FakeLoader) -> None:
        BgeRerankerV2M3(batch_size=4).rerank("a query", candidates("a", "b"))
        _, _, kwargs = loader.model.calls[0]
        assert kwargs["batch_size"] == 4

    def test_progress_bar_is_suppressed(self, loader: FakeLoader) -> None:
        """Reranking runs inside a request or an RQ worker; a progress bar is log noise."""
        BgeRerankerV2M3().rerank("a query", candidates("a"))
        _, _, kwargs = loader.model.calls[0]
        assert kwargs["show_progress_bar"] is False

    def test_a_long_shortlist_is_handed_over_in_one_call(self, loader: FakeLoader) -> None:
        """Batching is sentence-transformers' job; pre-splitting would defeat its
        internal length sorting."""
        BgeRerankerV2M3(batch_size=2).rerank("a query", candidates(*[f"c{i}" for i in range(50)]))
        assert len(loader.model.calls) == 1
        assert len(loader.model.calls[0][1]) == 50


class TestValidation:
    @pytest.mark.parametrize("query", ["", "   ", "\n\t"])
    def test_empty_query_is_rejected(self, loader: FakeLoader, query: str) -> None:
        with pytest.raises(ValueError, match="empty query"):
            BgeRerankerV2M3().rerank(query, candidates("text"))

    @pytest.mark.parametrize("top_n", [0, -1])
    def test_non_positive_top_n_is_rejected(self, loader: FakeLoader, top_n: int) -> None:
        with pytest.raises(ValueError, match="top_n must be at least 1"):
            BgeRerankerV2M3().rerank("a query", candidates("text"), top_n)

    def test_nothing_is_scored_when_validation_fails(self, loader: FakeLoader) -> None:
        with pytest.raises(ValueError):
            BgeRerankerV2M3().rerank("", candidates("text"))
        assert loader.load_count == 0

    def test_an_empty_shortlist_is_not_an_error(self, loader: FakeLoader) -> None:
        """A retriever legitimately returns nothing when a filter matches no papers."""
        assert BgeRerankerV2M3().rerank("a query", ()) == ()

    @pytest.mark.parametrize("model_id", ["", "   "])
    def test_blank_model_id_is_rejected(self, model_id: str) -> None:
        with pytest.raises(ValueError, match="model_id"):
            CrossEncoderReranker(model_id)

    @pytest.mark.parametrize("batch_size", [0, -1])
    def test_non_positive_batch_size_is_rejected(self, batch_size: int) -> None:
        with pytest.raises(ValueError, match="batch_size must be positive"):
            BgeRerankerV2M3(batch_size=batch_size)


class TestWithARealRetriever:
    def test_retrieve_deep_then_rerank_shallow(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """The pipeline shape, with a real retriever and a scripted reranker.

        Proves the two stages compose without conversion code -- a retriever's
        output is a reranker's input -- and that the deep-to-shallow narrowing
        works on results that came from an actual search rather than a literal.
        """
        chunks = [
            make_chunk(0, "alpha methods"),
            make_chunk(1, "beta lexical scoring"),
            make_chunk(2, "gamma unrelated prose"),
        ]
        store = ChromaVectorStore(KeywordEmbedder(), persist_directory=str(tmp_path))
        store.add(chunks)
        retrieved = DenseRetriever(store).retrieve("alpha", k=3)
        assert len(retrieved) == 3

        # Invert the retriever's ranking, so passing is only possible if the
        # reranker's judgement is what decided the final order.
        scores = {result.chunk.text: float(i) for i, result in enumerate(retrieved)}
        monkeypatch.setattr(ce_module, "_load_cross_encoder", FakeLoader(scores))

        reranked = BgeRerankerV2M3().rerank("alpha", retrieved, top_n=2)
        assert [r.chunk.text for r in reranked] == [
            retrieved[-1].chunk.text,
            retrieved[-2].chunk.text,
        ]
