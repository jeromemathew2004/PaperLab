"""Hybrid retrieval by Reciprocal Rank Fusion.

Combines several retrievers -- in v1, dense and BM25 -- into one ranking.

**Fusion is on rank, not score.** A cosine similarity sits in ``[-1, 1]``; a
BM25 score is an unbounded term-weight sum whose scale depends on the corpus.
Adding or averaging them would silently let whichever retriever happens to
produce larger numbers dominate, and normalising them requires knowing each
retriever's distribution, which changes per query. RRF sidesteps this entirely
by using only the *position* a chunk reached::

    score(chunk) = Σ  1 / (rrf_k + rank_r(chunk))
                   r

Each retriever contributes at most ``1 / (rrf_k + 1)``, so no single one can
overwhelm the others, and a chunk that both retrievers rank highly beats a chunk
that only one of them loves. That is the behaviour hybrid retrieval exists for.

The output ``score`` is an RRF score. It is not comparable to the dense or BM25
scores it was built from -- see :class:`~core.retrieval.vector_store.base.SearchResult`.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.chunking.chunk import Chunk
from core.parser.document import SectionKind
from core.registry import register
from core.retrieval.base import DEFAULT_TOP_K, Retriever
from core.retrieval.vector_store.base import SearchResult

__all__ = ["DEFAULT_CANDIDATE_K", "DEFAULT_RRF_K", "HybridRetriever"]

DEFAULT_RRF_K = 60
"""The constant from the original RRF paper (Cormack et al., 2009).

It damps the difference between adjacent top ranks: with ``rrf_k=60``, ranks 1
and 2 differ by ~1.6%, so a chunk must be ranked well by *several* retrievers to
climb rather than winning on one retriever's narrow preference. A small value
(say 1) would make rank 1 worth twice rank 2 and effectively let a single
retriever decide.
"""

DEFAULT_CANDIDATE_K = 50
"""How deep to read each retriever before fusing.

Fusing only the top ``k`` from each would discard exactly the evidence RRF is
for: a chunk ranked 1st by BM25 and 15th by dense is a strong hybrid result, but
invisible if dense was only asked for 10.
"""


@register("retrieval", "hybrid")
class HybridRetriever(Retriever):
    """Fuses several retrievers' rankings with Reciprocal Rank Fusion.

    Args:
        retrievers: The retrievers to combine, e.g. a
            :class:`~core.retrieval.dense.DenseRetriever` and a
            :class:`~core.retrieval.bm25.BM25Retriever`. Order does not affect
            the result -- RRF is symmetric.
        rrf_k: Rank-damping constant. See :data:`DEFAULT_RRF_K`.
        candidate_k: How many results to read from each retriever before fusing.
            See :data:`DEFAULT_CANDIDATE_K`.

    Raises:
        ValueError: If no retrievers are given, or the constants are not
            positive.
    """

    def __init__(
        self,
        retrievers: Sequence[Retriever],
        *,
        rrf_k: int = DEFAULT_RRF_K,
        candidate_k: int = DEFAULT_CANDIDATE_K,
    ) -> None:
        if not retrievers:
            raise ValueError("HybridRetriever needs at least one retriever to fuse.")
        if rrf_k < 1:
            raise ValueError(f"rrf_k must be at least 1; got {rrf_k}.")
        if candidate_k < 1:
            raise ValueError(f"candidate_k must be at least 1; got {candidate_k}.")
        self._retrievers = tuple(retrievers)
        self._rrf_k = rrf_k
        self._candidate_k = candidate_k

    @property
    def retrievers(self) -> tuple[Retriever, ...]:
        """The retrievers being fused."""
        return self._retrievers

    def retrieve(
        self,
        query: str,
        k: int = DEFAULT_TOP_K,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Return the ``k`` best chunks after fusion. See :meth:`Retriever.retrieve`.

        Validation is delegated to the wrapped retrievers, so an empty query or
        a non-positive ``k`` raises exactly as it would for any single strategy.
        """
        if k < 1:
            raise ValueError(f"k must be at least 1; got {k}.")

        depth = max(k, self._candidate_k)
        scores: dict[str, float] = {}
        chunks: dict[str, Chunk] = {}

        for retriever in self._retrievers:
            results = retriever.retrieve(
                query,
                depth,
                document_checksums=document_checksums,
                sections=sections,
            )
            for rank, result in enumerate(results, start=1):
                chunk_id = result.chunk.id
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (self._rrf_k + rank)
                # Keep the first chunk seen for an id. Retrievers reading the
                # same corpus return equal chunks, so this only decides which
                # identical object is kept.
                chunks.setdefault(chunk_id, result.chunk)

        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        return tuple(
            SearchResult(chunk=chunks[chunk_id], score=score) for chunk_id, score in ranked[:k]
        )
