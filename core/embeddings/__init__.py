"""Embedding models: text in, dense vectors out.

Importing this package registers every bundled model under :mod:`core.registry`,
so ``registry.get("embeddings", "bge-small")`` resolves without the caller
importing the implementation module directly.

Importing it does *not* load any weights -- that happens on the first call to an
embedder, or explicitly via ``embedder.load()``.
"""

from core.embeddings.embedder import Embedder, Vector
from core.embeddings.sentence_transformer import (
    BGE_SMALL,
    DEFAULT_BATCH_SIZE,
    E5_BASE,
    BgeSmallEmbedder,
    E5BaseEmbedder,
    EmbeddingModelSpec,
    SentenceTransformerEmbedder,
)

__all__ = [
    "BGE_SMALL",
    "DEFAULT_BATCH_SIZE",
    "E5_BASE",
    "BgeSmallEmbedder",
    "E5BaseEmbedder",
    "Embedder",
    "EmbeddingModelSpec",
    "SentenceTransformerEmbedder",
    "Vector",
]
