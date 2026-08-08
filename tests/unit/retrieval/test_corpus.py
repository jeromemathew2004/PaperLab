"""Unit tests for the lexical index's staleness handling.

The thing worth testing is the *decision*, not BM25: when does this reload, and
when does it decline to? Both directions are failures with a cost. Reloading
every request makes each query pay O(corpus); never reloading is the bug this
exists to fix — a paper ingested by a worker that the API's index cannot see.

The fake unit of work counts loads, which is the only way to observe a cache
that is working correctly: a correct cache and a broken one return the same
chunks.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import cast

from core.chunking.chunk import Chunk, make_chunk_id
from core.db.repositories import (
    ChunkRepository,
    ExperimentRepository,
    IndexVersionRepository,
    PaperRepository,
)
from core.db.unit_of_work import UnitOfWork
from core.parser.document import SectionKind
from core.retrieval.corpus import LexicalIndex

CHECKSUM = "a" * 64


def corpus(*texts: str) -> list[Chunk]:
    return [
        Chunk(
            id=make_chunk_id(CHECKSUM, index),
            document_checksum=CHECKSUM,
            index=index,
            text=text,
            page_number=index + 1,
            section=SectionKind.METHODOLOGY,
            section_title="Methods",
        )
        for index, text in enumerate(texts)
    ]


class FakeChunkRepository(ChunkRepository):
    """Serves a corpus that a test can change, and counts full loads."""

    def __init__(self, chunks: Sequence[Chunk]) -> None:
        super().__init__(cast("object", None))  # type: ignore[arg-type]
        self.chunks = list(chunks)
        self.updated_at = "2026-08-06 12:00:00"
        self.loads = 0
        self.fingerprints = 0

    def list_corpus(self) -> list[Chunk]:
        self.loads += 1
        return list(self.chunks)

    def corpus_fingerprint(self) -> tuple[int, str]:
        self.fingerprints += 1
        return len(self.chunks), self.updated_at


class FakeUnitOfWork:
    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self.chunks = FakeChunkRepository(chunks)

    @contextmanager
    def __call__(self) -> Iterator[UnitOfWork]:
        yield UnitOfWork(
            papers=cast(PaperRepository, None),
            chunks=self.chunks,
            index_versions=cast(IndexVersionRepository, None),
            experiments=cast(ExperimentRepository, None),
        )


class TestFirstUse:
    def test_loads_the_corpus_on_the_first_call(self) -> None:
        uow = FakeUnitOfWork(corpus("transformers use self-attention"))

        retriever = LexicalIndex(uow).retriever()

        assert uow.chunks.loads == 1
        assert retriever.corpus_size == 1

    def test_building_the_index_reads_nothing(self) -> None:
        """Constructing one must be free: the API builds it at import time."""
        uow = FakeUnitOfWork(corpus("anything"))

        LexicalIndex(uow)

        assert uow.chunks.loads == 0
        assert uow.chunks.fingerprints == 0

    def test_an_empty_corpus_still_loads_only_once(self) -> None:
        """(0, ts) is a real fingerprint, not a "never loaded" sentinel — an
        empty database must not reload on every request."""
        uow = FakeUnitOfWork([])
        index = LexicalIndex(uow)

        index.retriever()
        index.retriever()

        assert uow.chunks.loads == 1


class TestStaleness:
    def test_an_unchanged_corpus_is_not_reloaded(self) -> None:
        uow = FakeUnitOfWork(corpus("one", "two"))
        index = LexicalIndex(uow)

        for _ in range(5):
            index.retriever()

        assert uow.chunks.loads == 1
        assert uow.chunks.fingerprints == 5

    def test_a_new_paper_triggers_a_reload(self) -> None:
        """The bug this module exists for: a worker ingests, the API must notice."""
        uow = FakeUnitOfWork(corpus("one"))
        index = LexicalIndex(uow)
        index.retriever()

        uow.chunks.chunks = corpus("one", "two")
        retriever = index.retriever()

        assert uow.chunks.loads == 2
        assert retriever.corpus_size == 2

    def test_a_reingest_of_the_same_size_triggers_a_reload(self) -> None:
        """Chunk count alone would miss this, which is why the timestamp is in
        the fingerprint."""
        uow = FakeUnitOfWork(corpus("one", "two"))
        index = LexicalIndex(uow)
        index.retriever()

        uow.chunks.chunks = corpus("replaced", "content")
        uow.chunks.updated_at = "2026-08-06 13:00:00"
        index.retriever()

        assert uow.chunks.loads == 2

    def test_a_deleted_paper_triggers_a_reload(self) -> None:
        uow = FakeUnitOfWork(corpus("one", "two"))
        index = LexicalIndex(uow)
        index.retriever()

        uow.chunks.chunks = corpus("one")
        assert index.retriever().corpus_size == 1


class TestIdentity:
    def test_returns_the_same_instance_across_reloads(self) -> None:
        """A HybridRetriever built earlier holds a reference to it. Handing back
        a new object would leave that half querying a corpus frozen in time."""
        uow = FakeUnitOfWork(corpus("one"))
        index = LexicalIndex(uow)
        first = index.retriever()

        uow.chunks.chunks = corpus("one", "two")
        second = index.retriever()

        assert first is second
        assert first.corpus_size == 2

    def test_the_refreshed_index_actually_searches_the_new_text(self) -> None:
        """Refreshing the corpus without rebuilding the index would return the
        chunks but rank them against stale term statistics."""
        uow = FakeUnitOfWork(corpus("recurrent networks process sequentially"))
        index = LexicalIndex(uow)
        index.retriever()

        uow.chunks.chunks = corpus(
            "recurrent networks process sequentially",
            "self-attention connects all positions in constant time",
        )
        results = index.retriever().retrieve("self-attention constant time", k=1)

        assert results
        assert "self-attention" in results[0].chunk.text
