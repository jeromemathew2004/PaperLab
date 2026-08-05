"""Reranking: cross-encoder reordering of a retriever's shortlist.

Importing this package registers every bundled reranker under the ``reranking``
category, so ``registry.get("reranking", "bge-reranker")`` resolves without the
caller importing the module that defines it.
"""

from core.reranking.base import DEFAULT_TOP_N, Reranker
from core.reranking.cross_encoder import (
    BGE_RERANKER_V2_M3,
    DEFAULT_BATCH_SIZE,
    BgeRerankerV2M3,
    CrossEncoderReranker,
)

__all__ = [
    "BGE_RERANKER_V2_M3",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_TOP_N",
    "BgeRerankerV2M3",
    "CrossEncoderReranker",
    "Reranker",
]
