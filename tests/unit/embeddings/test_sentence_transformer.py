"""Unit tests for the sentence-transformers embedder.

None of these download weights. The single seam
:func:`core.embeddings.sentence_transformer._load_sentence_transformer` is
replaced with a fake, which lets the tests assert on the things that are easy to
get silently wrong and impossible to see from an output vector: which prefix was
applied to which side, that the model is loaded once and only when needed, and
that encoding is asked for normalized output.

Tests that exercise the real checkpoints live in
``tests/integration/test_embeddings.py``.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from core import registry
from core.embeddings import (
    BGE_SMALL,
    E5_BASE,
    BgeSmallEmbedder,
    E5BaseEmbedder,
    Embedder,
    EmbeddingModelSpec,
    SentenceTransformerEmbedder,
)
from core.embeddings import sentence_transformer as st_module


class FakeSentenceTransformer:
    """Stands in for a loaded checkpoint, recording how it was called."""

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def get_sentence_embedding_dimension(self) -> int:
        return self.dimension

    def encode(self, texts: list[str], **kwargs: Any) -> Any:
        self.calls.append((list(texts), kwargs))
        # Deterministic and distinct per input, so ordering is checkable.
        return np.array(
            [[float(len(text))] * self.dimension for text in texts],
            dtype=np.float32,
        )

    @property
    def encoded_texts(self) -> list[str]:
        """Every text passed to :meth:`encode`, flattened across calls."""
        return [text for texts, _ in self.calls for text in texts]


class FakeLoader:
    """Replacement for ``_load_sentence_transformer`` that counts loads."""

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension
        self.load_count = 0
        self.model_ids: list[str] = []
        self.devices: list[str | None] = []
        self.model = FakeSentenceTransformer(dimension)

    def __call__(self, model_id: str, device: str | None) -> FakeSentenceTransformer:
        self.load_count += 1
        self.model_ids.append(model_id)
        self.devices.append(device)
        return self.model


@pytest.fixture
def loader(monkeypatch: pytest.MonkeyPatch) -> FakeLoader:
    """Intercept weight loading for the default 384-dimensional model."""
    fake = FakeLoader()
    monkeypatch.setattr(st_module, "_load_sentence_transformer", fake)
    return fake


class TestRegistration:
    def test_both_mvp_models_are_registered(self) -> None:
        assert registry.available("embeddings") == ["bge-small", "e5-base"]

    def test_config_name_resolves_to_the_default_model(self) -> None:
        """``configs/default.yaml`` says ``embedding_model: bge-small``."""
        assert registry.get("embeddings", "bge-small") is BgeSmallEmbedder

    def test_registered_classes_construct_without_arguments(self) -> None:
        """The pipeline builder resolves a class and instantiates it as-is."""
        cls = registry.get("embeddings", "e5-base")
        embedder = cls()
        assert isinstance(embedder, Embedder)
        assert embedder.name == "e5-base"

    def test_unknown_name_lists_the_valid_options(self) -> None:
        with pytest.raises(registry.RegistryError, match="bge-small"):
            registry.get("embeddings", "bge-tiny")


class TestIdentity:
    def test_reports_spec_identity_without_loading(self, loader: FakeLoader) -> None:
        embedder = BgeSmallEmbedder()
        assert embedder.name == "bge-small"
        assert embedder.model_id == "BAAI/bge-small-en-v1.5"
        assert embedder.dimension == 384
        assert loader.load_count == 0

    def test_comparison_model_differs_in_width(self) -> None:
        assert E5BaseEmbedder().dimension == 768
        assert BgeSmallEmbedder().dimension == 384

    def test_specs_use_collection_safe_names(self) -> None:
        """The name becomes half of a ``{model}::{version}`` collection namespace."""
        for spec in (BGE_SMALL, E5_BASE):
            assert spec.name.replace("-", "").replace("_", "").isalnum()

    def test_spec_is_immutable(self) -> None:
        with pytest.raises(AttributeError):
            BGE_SMALL.dimension = 512  # type: ignore[misc]


class TestLazyLoading:
    def test_construction_loads_nothing(self, loader: FakeLoader) -> None:
        SentenceTransformerEmbedder(BGE_SMALL)
        assert loader.load_count == 0

    def test_first_embed_triggers_the_load(self, loader: FakeLoader) -> None:
        embedder = BgeSmallEmbedder()
        assert not embedder.is_loaded
        embedder.embed_query("what is attention")
        assert embedder.is_loaded
        assert loader.load_count == 1

    def test_model_is_loaded_once_across_many_calls(self, loader: FakeLoader) -> None:
        embedder = BgeSmallEmbedder()
        embedder.embed_query("first")
        embedder.embed_passages(["second", "third"])
        embedder.embed_query("fourth")
        assert loader.load_count == 1

    def test_explicit_load_is_idempotent(self, loader: FakeLoader) -> None:
        embedder = BgeSmallEmbedder()
        embedder.load()
        embedder.load()
        assert loader.load_count == 1

    def test_empty_passage_list_short_circuits_before_loading(self, loader: FakeLoader) -> None:
        assert BgeSmallEmbedder().embed_passages([]) == ()
        assert loader.load_count == 0

    def test_checkpoint_id_and_device_reach_the_loader(self, loader: FakeLoader) -> None:
        BgeSmallEmbedder(device="cpu").load()
        assert loader.model_ids == ["BAAI/bge-small-en-v1.5"]
        assert loader.devices == ["cpu"]

    def test_device_defaults_to_the_library_choice(self, loader: FakeLoader) -> None:
        BgeSmallEmbedder().load()
        assert loader.devices == [None]


class TestPrefixes:
    def test_bge_prefixes_queries_only(self, loader: FakeLoader) -> None:
        embedder = BgeSmallEmbedder()
        embedder.embed_query("what is attention")
        embedder.embed_passages(["Attention weights the input."])
        assert loader.model.encoded_texts == [
            "Represent this sentence for searching relevant passages: what is attention",
            "Attention weights the input.",
        ]

    def test_e5_prefixes_both_sides_differently(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = FakeLoader(dimension=768)
        monkeypatch.setattr(st_module, "_load_sentence_transformer", fake)
        embedder = E5BaseEmbedder()
        embedder.embed_query("what is attention")
        embedder.embed_passages(["Attention weights the input."])
        assert fake.model.encoded_texts == [
            "query: what is attention",
            "passage: Attention weights the input.",
        ]

    def test_query_and_passage_prefixes_are_not_swapped(self, loader: FakeLoader) -> None:
        """The asymmetry is the whole reason these are separate methods."""
        embedder = SentenceTransformerEmbedder(
            EmbeddingModelSpec(
                name="fake",
                model_id="fake/model",
                dimension=384,
                query_prefix="Q: ",
                passage_prefix="P: ",
            )
        )
        embedder.embed_query("text")
        embedder.embed_passages(["text"])
        assert loader.model.encoded_texts == ["Q: text", "P: text"]

    def test_caller_supplied_text_is_otherwise_untouched(self, loader: FakeLoader) -> None:
        passage = "  Leading and trailing space, and\na newline.  "
        BgeSmallEmbedder().embed_passages([passage])
        assert loader.model.encoded_texts == [passage]


class TestEncoding:
    def test_returns_one_vector_per_passage_in_order(self, loader: FakeLoader) -> None:
        vectors = BgeSmallEmbedder().embed_passages(["a", "bb", "ccc"])
        assert len(vectors) == 3
        # The fake encodes text length, so order is verifiable.
        assert [vector[0] for vector in vectors] == [1.0, 2.0, 3.0]

    def test_vectors_are_float_tuples_of_the_declared_width(self, loader: FakeLoader) -> None:
        (vector,) = BgeSmallEmbedder().embed_passages(["a passage"])
        assert isinstance(vector, tuple)
        assert len(vector) == 384
        assert all(isinstance(value, float) for value in vector)

    def test_query_returns_a_single_flat_vector(self, loader: FakeLoader) -> None:
        vector = BgeSmallEmbedder().embed_query("a query")
        assert isinstance(vector, tuple)
        assert len(vector) == 384

    def test_encoding_always_requests_normalized_vectors(self, loader: FakeLoader) -> None:
        """Mixed normalization in one collection ranks incoherently and raises nothing."""
        embedder = BgeSmallEmbedder()
        embedder.embed_passages(["a"])
        embedder.embed_query("b")
        assert all(kwargs["normalize_embeddings"] is True for _, kwargs in loader.model.calls)

    def test_batch_size_reaches_the_model(self, loader: FakeLoader) -> None:
        BgeSmallEmbedder(batch_size=8).embed_passages(["a", "b"])
        _, kwargs = loader.model.calls[0]
        assert kwargs["batch_size"] == 8

    def test_progress_bar_is_suppressed(self, loader: FakeLoader) -> None:
        """Ingestion runs inside an RQ worker; a progress bar there is log noise."""
        BgeSmallEmbedder().embed_passages(["a"])
        _, kwargs = loader.model.calls[0]
        assert kwargs["show_progress_bar"] is False

    def test_a_large_batch_is_handed_over_in_one_call(self, loader: FakeLoader) -> None:
        """Batching is sentence-transformers' job; we must not pre-split and
        defeat its internal length sorting."""
        BgeSmallEmbedder(batch_size=2).embed_passages([f"passage {i}" for i in range(10)])
        assert len(loader.model.calls) == 1
        assert len(loader.model.calls[0][0]) == 10


class TestValidation:
    @pytest.mark.parametrize("text", ["", "   ", "\n\t"])
    def test_empty_query_is_rejected(self, loader: FakeLoader, text: str) -> None:
        with pytest.raises(ValueError, match="empty query"):
            BgeSmallEmbedder().embed_query(text)

    @pytest.mark.parametrize("text", ["", "   ", "\n\t"])
    def test_empty_passage_is_rejected(self, loader: FakeLoader, text: str) -> None:
        with pytest.raises(ValueError, match="empty passage"):
            BgeSmallEmbedder().embed_passages(["fine", text])

    def test_rejected_passage_error_locates_the_offender(self, loader: FakeLoader) -> None:
        with pytest.raises(ValueError, match="index 1 of 3"):
            BgeSmallEmbedder().embed_passages(["fine", "", "also fine"])

    def test_nothing_is_encoded_when_validation_fails(self, loader: FakeLoader) -> None:
        with pytest.raises(ValueError):
            BgeSmallEmbedder().embed_passages(["fine", ""])
        assert loader.load_count == 0

    @pytest.mark.parametrize("batch_size", [0, -1])
    def test_non_positive_batch_size_is_rejected(self, batch_size: int) -> None:
        with pytest.raises(ValueError, match="batch_size must be positive"):
            BgeSmallEmbedder(batch_size=batch_size)

    def test_declared_dimension_is_verified_against_the_checkpoint(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A wrong spec would otherwise surface as a vector-store insert failure."""
        monkeypatch.setattr(st_module, "_load_sentence_transformer", FakeLoader(dimension=768))
        with pytest.raises(ValueError, match="768-dimensional"):
            BgeSmallEmbedder().embed_query("anything")

    def test_dimension_mismatch_leaves_the_embedder_unloaded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(st_module, "_load_sentence_transformer", FakeLoader(dimension=768))
        embedder = BgeSmallEmbedder()
        with pytest.raises(ValueError):
            embedder.load()
        assert not embedder.is_loaded
