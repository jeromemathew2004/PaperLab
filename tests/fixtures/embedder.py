"""A deterministic in-memory :class:`Embedder` for tests that need vectors, not weights.

Anything downstream of embeddings -- the vector store now, the retrievers next --
needs *an* embedder to exist, but almost none of those tests are about the
embedding model itself. Loading real weights for them would make the default test
run slow and network-dependent, which is what the ``integration`` marker exists
to keep out.

:class:`KeywordEmbedder` maps each keyword to its own axis in a small vector
space, so similarity is exactly predictable: text containing ``alpha`` scores 1.0
against the query ``alpha`` and 0.0 against ``beta``. That makes ranking
assertions exact rather than approximate, which is the property real weights
cannot offer.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from core.embeddings.embedder import Embedder, Vector

__all__ = ["DEFAULT_KEYWORDS", "KeywordEmbedder"]

DEFAULT_KEYWORDS: tuple[str, ...] = ("alpha", "beta", "gamma", "delta")
"""Nonsense keywords, deliberately: real words would invite tests that assert on
semantics this fake has no way to model."""


class KeywordEmbedder(Embedder):
    """Embeds text by which keywords it contains, one axis per keyword.

    Text matching no keyword lands on the normalized all-ones diagonal, so it is
    equidistant from every axis and never accidentally ranks first.

    Args:
        keywords: One axis per keyword, in order. Determines ``dimension``.
        name: Registry name to report, which becomes half of the collection
            namespace. Kept short and collection-name-legal by default.
    """

    def __init__(
        self,
        keywords: Sequence[str] = DEFAULT_KEYWORDS,
        *,
        name: str = "fake",
    ) -> None:
        if not keywords:
            raise ValueError("KeywordEmbedder needs at least one keyword.")
        self._keywords = tuple(keywords)
        self._name = name
        self.embedded_passages: list[str] = []
        """Every passage text passed in, so tests can assert on the passage side."""
        self.embedded_queries: list[str] = []
        """Every query text passed in, so tests can assert on the query side."""

    @property
    def name(self) -> str:
        return self._name

    @property
    def model_id(self) -> str:
        return f"test/{self._name}"

    @property
    def dimension(self) -> int:
        return len(self._keywords)

    def _vector(self, text: str) -> Vector:
        lowered = text.lower()
        axes = [1.0 if keyword in lowered else 0.0 for keyword in self._keywords]
        if not any(axes):
            axes = [1.0] * self.dimension
        norm = math.sqrt(sum(axis * axis for axis in axes))
        return tuple(axis / norm for axis in axes)

    def embed_passages(self, texts: Sequence[str]) -> tuple[Vector, ...]:
        for text in texts:
            if not text or not text.strip():
                raise ValueError("Cannot embed empty text.")
        self.embedded_passages.extend(texts)
        return tuple(self._vector(text) for text in texts)

    def embed_query(self, text: str) -> Vector:
        if not text or not text.strip():
            raise ValueError("Cannot embed empty text.")
        self.embedded_queries.append(text)
        return self._vector(text)
