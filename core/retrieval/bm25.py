"""BM25 lexical retrieval.

Dense retrieval matches meaning; BM25 matches words. That difference is why both
are in the MVP rather than one: a query naming an exact term a paper uses --
``"BM25"``, ``"ADAM optimizer"``, a dataset name -- is often served better by
lexical matching than by an embedding that has smoothed the term into a
neighbourhood. Comparing the two is this project's thesis, not a detail.

The index is built once from a fixed chunk corpus and held in memory. It does
not observe later ingestion: a paper added afterwards is invisible to this
retriever until it is reconstructed. That is a deliberate MVP simplification
rather than an oversight -- an incrementally-updatable lexical index is a
different piece of machinery, and the corpus here is a curated benchmark set
that changes between runs, not continuously.

Filtering uses ``bm25s``' ``weight_mask`` so that ``k`` still means "k results
after filtering". Retrieving ``k`` and filtering afterwards would silently
return fewer.
"""

from __future__ import annotations

from collections.abc import Sequence

import bm25s
import numpy as np

from core.chunking.chunk import Chunk
from core.parser.document import SectionKind
from core.registry import register
from core.retrieval.base import DEFAULT_TOP_K, Retriever
from core.retrieval.vector_store.base import SearchResult

__all__ = ["BM25Retriever"]

_STOPWORDS = "en"
"""``bm25s``' built-in English stopword list. Academic prose is English-only for
v1 (``PRD.md``), and dropping "the"/"of" keeps them from dominating scores."""


@register("retrieval", "bm25")
class BM25Retriever(Retriever):
    """Ranks chunks by BM25 term-weight score.

    Args:
        chunks: The corpus to index, in any order. Held as given, so the
            retriever can return the exact :class:`Chunk` for a hit.
        k1: Term-frequency saturation. The ``bm25s`` default.
        b: Length normalisation. The ``bm25s`` default.
    """

    def __init__(self, chunks: Sequence[Chunk], *, k1: float = 1.5, b: float = 0.75) -> None:
        self._k1 = k1
        self._b = b
        self._chunks: tuple[Chunk, ...] = ()
        self._bm25: bm25s.BM25 | None = None
        self.refresh(chunks)

    def refresh(self, chunks: Sequence[Chunk]) -> None:
        """Replace the corpus and rebuild the index over it.

        Args:
            chunks: The new corpus, in any order. Held as given, so the
                retriever can return the exact :class:`Chunk` for a hit.

        Rebuilds rather than updates: ``bm25s`` computes its term statistics
        over the whole corpus at index time, so a document added incrementally
        would carry IDF values from a corpus that no longer exists. Rebuilding
        is O(corpus) and therefore not something to do per request -- see
        :class:`~core.retrieval.corpus.LexicalIndex`, which is what decides
        when to call this.
        """
        self._chunks = tuple(chunks)
        self._bm25 = None
        if not self._chunks:
            # bm25s cannot index an empty corpus, and an empty corpus is a
            # legitimate state (nothing ingested yet) rather than an error.
            return
        corpus_tokens = bm25s.tokenize(
            [chunk.text for chunk in self._chunks],
            stopwords=_STOPWORDS,
            show_progress=False,
        )
        self._bm25 = bm25s.BM25(k1=self._k1, b=self._b)
        self._bm25.index(corpus_tokens, show_progress=False)

    @property
    def corpus_size(self) -> int:
        """How many chunks are indexed."""
        return len(self._chunks)

    def retrieve(
        self,
        query: str,
        k: int = DEFAULT_TOP_K,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Return the ``k`` highest-scoring chunks. See :meth:`Retriever.retrieve`."""
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string.")
        if k < 1:
            raise ValueError(f"k must be at least 1; got {k}.")
        if self._bm25 is None:
            return ()

        mask = self._eligible(document_checksums, sections)
        eligible = int(mask.sum())
        if eligible == 0:
            return ()

        query_tokens = bm25s.tokenize(query, stopwords=_STOPWORDS, show_progress=False)
        indexes, scores = self._bm25.retrieve(
            query_tokens,
            k=min(k, eligible),
            weight_mask=mask,
            show_progress=False,
        )

        results = []
        for position, score in zip(indexes[0], scores[0], strict=True):
            # A zero score means no query term matched; returning it would pad
            # the results with chunks that are not relevant in any sense.
            if score <= 0:
                continue
            results.append(SearchResult(chunk=self._chunks[int(position)], score=float(score)))
        return tuple(results)

    def _eligible(
        self,
        document_checksums: Sequence[str] | None,
        sections: Sequence[SectionKind] | None,
    ) -> np.ndarray:
        """A 1.0/0.0 mask over the corpus marking which chunks may be returned.

        An absent *or empty* filter means "no restriction", matching
        :meth:`Retriever.retrieve` and the vector store.
        """
        mask = np.ones(len(self._chunks), dtype=np.float32)
        if document_checksums:
            allowed = set(document_checksums)
            for i, chunk in enumerate(self._chunks):
                if chunk.document_checksum not in allowed:
                    mask[i] = 0.0
        if sections:
            allowed_sections = set(sections)
            for i, chunk in enumerate(self._chunks):
                if chunk.section not in allowed_sections:
                    mask[i] = 0.0
        return mask
