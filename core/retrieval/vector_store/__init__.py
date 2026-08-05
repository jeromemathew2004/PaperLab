"""Vector store abstraction and concrete implementations (ChromaDB for v1).

Importing this package registers every bundled implementation under the
``vector_store`` category, so ``registry.get("vector_store", "chromadb")``
resolves without the caller importing the module that defines it.
"""

from core.retrieval.vector_store.base import (
    DEFAULT_INDEX_VERSION,
    LOGICAL_NAME_SEPARATOR,
    SearchResult,
    VectorStore,
    logical_collection_name,
    physical_collection_name,
)
from core.retrieval.vector_store.chroma import ChromaVectorStore

__all__ = [
    "DEFAULT_INDEX_VERSION",
    "LOGICAL_NAME_SEPARATOR",
    "ChromaVectorStore",
    "SearchResult",
    "VectorStore",
    "logical_collection_name",
    "physical_collection_name",
]
