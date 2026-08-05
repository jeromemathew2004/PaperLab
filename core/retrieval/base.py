"""The retrieval interface every strategy implements.

A :class:`Retriever` answers "which chunks are most relevant to this query?".
Dense, BM25, and hybrid all sit behind this one method so that comparing them is
a config change rather than a code change -- retrieval-strategy comparison is
this project's actual thesis (``PRD.md`` §5a), and it only works if the
strategies are genuinely interchangeable.

Results reuse :class:`~core.retrieval.vector_store.base.SearchResult` rather
than introducing a retrieval-specific type. A retriever returns exactly what a
vector store does -- a chunk and a score -- and a second near-identical
dataclass would only invite conversion code between them.

**Scores are comparable within one retriever, not across retrievers.** A dense
score is a cosine similarity; a BM25 score is an unbounded term-weight sum.
Anything fusing two retrievers must therefore work from *ranks*, which is
exactly what :class:`~core.retrieval.hybrid.HybridRetriever` does.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult

__all__ = ["DEFAULT_TOP_K", "Retriever"]

DEFAULT_TOP_K = 10
"""Chunks returned when a caller does not say. Large enough to give the reranker
something to reorder, small enough to fit a generation prompt afterwards."""


class Retriever(ABC):
    """Finds the chunks most relevant to a query."""

    @abstractmethod
    def retrieve(
        self,
        query: str,
        k: int = DEFAULT_TOP_K,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Return the ``k`` most relevant chunks, best first.

        Args:
            query: Natural-language search text.
            k: Maximum results to return.
            document_checksums: Restrict to these papers. ``None`` or empty
                searches all of them -- an absent filter and a filter naming
                nothing both mean "no restriction".
            sections: Restrict to these section kinds, same handling.

        Returns:
            Results in descending score order, at most ``k`` long and possibly
            shorter or empty.

        Raises:
            ValueError: If ``query`` is empty or whitespace-only, or ``k`` < 1.
        """
