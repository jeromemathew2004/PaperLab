"""Integration tests that load the real embedding checkpoints.

Excluded from the default run and from CI (``pytest -m "not integration"``)
because they download several hundred megabytes of weights on first execution.
Run them deliberately::

    uv run pytest -m integration

They exist to catch the things a fake cannot: that the declared dimensions match
the published checkpoints, that vectors really come back normalized, and that
the prefixes are the ones these models were trained with -- a wrong prefix
produces perfectly valid vectors that simply retrieve worse.
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from core.embeddings import BGE_SMALL, BgeSmallEmbedder, E5BaseEmbedder, SentenceTransformerEmbedder

pytestmark = pytest.mark.integration

QUERY = "How do transformer models handle long-range dependencies?"
RELEVANT = (
    "Self-attention lets every token attend directly to every other token, so "
    "the path length between distant positions is constant rather than linear."
)
IRRELEVANT = "We baked the sourdough at 230 degrees for forty minutes."


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


@pytest.fixture(scope="module")
def bge() -> BgeSmallEmbedder:
    embedder = BgeSmallEmbedder(device="cpu")
    embedder.load()
    return embedder


class TestRealCheckpoints:
    def test_bge_matches_its_declared_dimension(self, bge: BgeSmallEmbedder) -> None:
        (vector,) = bge.embed_passages([RELEVANT])
        assert len(vector) == bge.dimension == 384

    def test_e5_matches_its_declared_dimension(self) -> None:
        embedder = E5BaseEmbedder(device="cpu")
        (vector,) = embedder.embed_passages([RELEVANT])
        assert len(vector) == embedder.dimension == 768

    def test_vectors_are_unit_length(self, bge: BgeSmallEmbedder) -> None:
        (vector,) = bge.embed_passages([RELEVANT])
        assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-5)

    def test_encoding_is_deterministic(self, bge: BgeSmallEmbedder) -> None:
        """Reproducibility is load-bearing for the evaluation harness."""
        first = bge.embed_passages([RELEVANT])
        second = bge.embed_passages([RELEVANT])
        assert all(
            math.isclose(a, b, abs_tol=1e-6) for a, b in zip(first[0], second[0], strict=True)
        )

    def test_batching_does_not_change_the_result(self, bge: BgeSmallEmbedder) -> None:
        """A chunk must embed identically whether it arrived alone or in a batch."""
        alone = bge.embed_passages([RELEVANT])[0]
        batched = bge.embed_passages([IRRELEVANT, RELEVANT, QUERY])[1]
        assert all(math.isclose(a, b, abs_tol=1e-5) for a, b in zip(alone, batched, strict=True))


class TestRetrievalBehaviour:
    def test_relevant_passage_outranks_an_unrelated_one(self, bge: BgeSmallEmbedder) -> None:
        query = bge.embed_query(QUERY)
        relevant, irrelevant = bge.embed_passages([RELEVANT, IRRELEVANT])
        assert cosine(query, relevant) > cosine(query, irrelevant)

    def test_e5_agrees_on_the_ranking(self) -> None:
        """Both models must be usable interchangeably by the retriever."""
        embedder = E5BaseEmbedder(device="cpu")
        query = embedder.embed_query(QUERY)
        relevant, irrelevant = embedder.embed_passages([RELEVANT, IRRELEVANT])
        assert cosine(query, relevant) > cosine(query, irrelevant)

    def test_the_query_prefix_changes_the_vector(self, bge: BgeSmallEmbedder) -> None:
        """Guards against a spec whose prefix silently became the empty string."""
        as_query = bge.embed_query(QUERY)
        as_passage = bge.embed_passages([QUERY])[0]
        assert cosine(as_query, as_passage) < 0.999

    def test_the_trained_prefix_beats_no_prefix(self, bge: BgeSmallEmbedder) -> None:
        """The reason the prefixes are in the spec rather than left to callers."""
        unprefixed = SentenceTransformerEmbedder(
            replace(BGE_SMALL, name="bge-small-noprefix", query_prefix=""),
            device="cpu",
        )
        relevant, irrelevant = bge.embed_passages([RELEVANT, IRRELEVANT])
        with_prefix = bge.embed_query(QUERY)
        without_prefix = unprefixed.embed_query(QUERY)
        margin_with = cosine(with_prefix, relevant) - cosine(with_prefix, irrelevant)
        margin_without = cosine(without_prefix, relevant) - cosine(without_prefix, irrelevant)
        assert margin_with > margin_without
