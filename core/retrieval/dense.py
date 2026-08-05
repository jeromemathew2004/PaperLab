"""Dense retrieval -- embedding similarity search, the v1 default.

Thin by design. The vector store already embeds the query, filters, and returns
scored chunks, so this adds nothing but the :class:`~core.retrieval.base.Retriever`
interface. That thinness is the point: it makes dense retrieval swappable with
BM25 and hybrid behind one method, which is what the strategy comparison needs.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.parser.document import SectionKind
from core.registry import register
from core.retrieval.base import DEFAULT_TOP_K, Retriever
from core.retrieval.vector_store.base import SearchResult, VectorStore

__all__ = ["DenseRetriever"]


@register("retrieval", "dense")
class DenseRetriever(Retriever):
    """Ranks chunks by embedding similarity to the query.

    Args:
        vector_store: The store to search. Its embedder decides how the query is
            encoded, so a store and its retriever are always the same model.
    """

    def __init__(self, vector_store: VectorStore) -> None:
        self._vector_store = vector_store

    @property
    def vector_store(self) -> VectorStore:
        """The backing store, exposed so hybrid retrieval can share one."""
        return self._vector_store

    def retrieve(
        self,
        query: str,
        k: int = DEFAULT_TOP_K,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Return the ``k`` most similar chunks. See :meth:`Retriever.retrieve`."""
        return self._vector_store.search(
            query,
            k,
            document_checksums=document_checksums,
            sections=sections,
        )
