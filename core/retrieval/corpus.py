"""Keeping an in-memory lexical index current with a corpus it cannot observe.

Dense retrieval has no version of this problem: Chroma is queried at request
time, so a paper ingested a second ago is found a second later. BM25 does: its
index is a data structure built from the whole corpus and held in this process's
memory, and nothing tells it a paper arrived.

**The obvious fix does not work here, and this module exists because of that.**
``core/engine.py`` recorded the decision as "the engine owns the refresh,
triggered by ingestion completing". That was written before the job queue
existed, and the queue invalidates it: ingestion now runs in an **RQ worker**,
a separate operating-system process that shares no memory with the API serving
queries. A worker calling ``refresh()`` would rebuild an index inside itself and
exit; the API's index would be exactly as stale as before. There is no
in-process event to hook, because the two events are not in one process.

**So currency is established by asking, not by being told.** Before serving a
query the index compares a cheap fingerprint of the corpus -- two aggregates
over the chunk table -- against the one it was built from, and rebuilds only
when they differ. One small query per request buys correctness across processes
with no new infrastructure: no pub/sub, no shared cache, no cache-invalidation
message that can be dropped while a worker restarts.

The costs are real and worth stating. A rebuild is O(corpus) and blocks the
request that triggers it, so the first query after an upload pays for the
reindex. At the MVP's scale -- a curated benchmark set of 12-15 papers, a few
thousand chunks -- that is a fraction of a second, against a model call measured
in tens of seconds. It stops being the right trade at a corpus size this project
does not target; the honest fix then is a lexical store that supports
incremental updates, not a cleverer cache.
"""

from __future__ import annotations

import logging

from core.chunking.chunk import Chunk
from core.db.unit_of_work import UnitOfWorkFactory
from core.retrieval.bm25 import BM25Retriever

__all__ = ["LexicalIndex"]

logger = logging.getLogger(__name__)

_UNBUILT = (-1, "")
"""A fingerprint no real corpus can produce, so the first call always builds.

``(0, "None")`` is the fingerprint of a genuinely empty corpus and would
otherwise be indistinguishable from "never loaded" -- which would make an empty
database rebuild on every request.
"""


class LexicalIndex:
    """A BM25 retriever over the whole corpus, rebuilt when the corpus changes.

    Args:
        unit_of_work: Opens the transaction the corpus is read in.
        k1: Term-frequency saturation, passed to
            :class:`~core.retrieval.bm25.BM25Retriever`.
        b: Length normalisation, likewise.

    Intended to be held for the life of a process -- one instance per API worker
    or CLI invocation. Building one is free; the first :meth:`retriever` call is
    what reads the corpus.
    """

    def __init__(
        self,
        unit_of_work: UnitOfWorkFactory,
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._retriever = BM25Retriever((), k1=k1, b=b)
        self._fingerprint: tuple[int, str] = _UNBUILT

    @property
    def corpus_size(self) -> int:
        """Chunks currently indexed, without checking whether that is current."""
        return self._retriever.corpus_size

    def retriever(self) -> BM25Retriever:
        """Return the BM25 retriever, reloading the corpus first if it changed.

        Returns:
            The same :class:`~core.retrieval.bm25.BM25Retriever` instance across
            calls, refreshed in place. Returning one instance matters: a
            :class:`~core.retrieval.hybrid.HybridRetriever` built earlier holds
            a reference to it, and would otherwise keep querying a stale copy
            while this one stayed current.
        """
        with self._unit_of_work() as uow:
            fingerprint = uow.chunks.corpus_fingerprint()
            if fingerprint == self._fingerprint:
                return self._retriever
            chunks: list[Chunk] = uow.chunks.list_corpus()

        logger.info(
            "Rebuilding the lexical index: %d chunks (was %d).",
            len(chunks),
            self._retriever.corpus_size,
        )
        self._retriever.refresh(chunks)
        self._fingerprint = fingerprint
        return self._retriever
