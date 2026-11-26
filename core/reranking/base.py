"""The reranking interface.

A :class:`Reranker` takes a retriever's shortlist and reorders it, keeping the
best few. It exists because retrieval and reranking judge relevance in
fundamentally different ways:

A bi-encoder retriever embeds the query and each passage *independently*, so a
passage's vector is fixed before the query is known. That is what makes retrieval
fast enough to run over a whole corpus -- and also what caps its accuracy, since
the two texts never meet. A cross-encoder reads ``(query, passage)`` jointly and
lets every query token attend to every passage token, which judges relevance far
better but costs one forward pass *per candidate*. Running it over the corpus is
infeasible; running it over 50 candidates is not.

Hence the shape the whole pipeline is built around: **retrieve deep, rerank
shallow.** Ask a retriever for ~50 candidates
(:data:`~core.retrieval.hybrid.DEFAULT_CANDIDATE_K` is 50 for this reason) and
let the reranker cut them to the handful that fit a generation prompt.

Rerankers consume and produce
:class:`~core.retrieval.vector_store.base.SearchResult`, the same type retrieval
speaks. That is what lets the ``Answer`` record carry ``retrieved_chunks`` and
``reranked_chunks`` as one uniform type, which is in turn what makes
Faithfulness scoring possible (``PRD.md`` §12) rather than a logging nicety.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from core.retrieval.vector_store.base import SearchResult

__all__ = ["DEFAULT_TOP_N", "Reranker"]

DEFAULT_TOP_N = 5
"""Chunks surviving reranking when a caller does not say.

Deliberately smaller than :data:`~core.retrieval.base.DEFAULT_TOP_K` (10): these
chunks are bound for a generation prompt, where every extra passage spends
context budget and dilutes the model's attention. The reranker's job is to make
a short list good enough that it does not need to be long.
"""


class Reranker(ABC):
    """Reorders a retriever's candidates by a more accurate relevance judgement."""

    @abstractmethod
    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        top_n: int = DEFAULT_TOP_N,
    ) -> tuple[SearchResult, ...]:
        """Return the ``top_n`` most relevant of ``results``, best first.

        Args:
            query: The natural-language query the candidates were retrieved for.
                Passed unmodified -- a cross-encoder is trained on raw pairs and
                takes no instruction prefix, unlike the embedders.
            results: Candidates from a :class:`~core.retrieval.base.Retriever`,
                in its order. Order is not required to be meaningful, but it is
                what breaks ties (see below).
            top_n: Maximum results to keep. More candidates than this is the
                normal case and the reason the method exists; fewer is fine and
                returns them all, reordered.

        Returns:
            A subsequence of ``results``, reordered, at most ``top_n`` long.
            Chunks are carried through unchanged, but each
            :attr:`~core.retrieval.vector_store.base.SearchResult.score` is
            **replaced** by the reranker's own -- a value from a different model
            on a different scale, not comparable to the retrieval score it
            supersedes. Implementations must break score ties by preserving the
            input order, so a reranker that genuinely cannot separate two
            candidates defers to retrieval rather than reshuffling them.

        Raises:
            ValueError: If ``query`` is empty or whitespace-only, or ``top_n``
                < 1. An empty ``results`` is not an error -- it returns ``()``.
        """
