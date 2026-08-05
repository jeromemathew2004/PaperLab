"""Retrieval strategies: dense, BM25, and hybrid.

Importing this package registers every bundled strategy under the ``retrieval``
category, so ``registry.get("retrieval", "dense")`` resolves without the caller
importing the module that defines it.
"""

from core.retrieval.base import DEFAULT_TOP_K, Retriever
from core.retrieval.bm25 import BM25Retriever
from core.retrieval.dense import DenseRetriever
from core.retrieval.hybrid import HybridRetriever

__all__ = [
    "DEFAULT_TOP_K",
    "BM25Retriever",
    "DenseRetriever",
    "HybridRetriever",
    "Retriever",
]
