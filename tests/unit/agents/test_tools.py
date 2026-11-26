"""Unit tests for the agent layer's deterministic tools.

``search_papers`` is the one with behaviour worth pinning: it lifts a chunk
ranking to a paper ranking, and the two ways that can go wrong quietly are
ranking by hit count (a length bias) and letting a paper appear twice (a fan-out
that researches the same paper in two parallel agents).
"""

from __future__ import annotations

import pytest

from core.agents.tools import fetch_paper_metadata, search_papers
from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult
from tests.unit.agents.stubs import (
    CHECKSUM,
    OTHER_CHECKSUM,
    FakeUnitOfWork,
    StubRetriever,
    passages,
)

THIRD_CHECKSUM = "c" * 64


def hits(*checksums: str) -> tuple[SearchResult, ...]:
    """One search result per checksum, in the order retrieval returned them."""
    return tuple(
        passages(f"chunk from {checksum[:4]}", checksum=checksum)[0] for checksum in checksums
    )


class TestSearchPapers:
    def test_ranks_papers_by_their_best_chunk(self) -> None:
        """Not by hit count: that rewards long and repetitive papers."""
        uow = FakeUnitOfWork()
        uow.papers.add(checksum=CHECKSUM, title="First")
        uow.papers.add(checksum=OTHER_CHECKSUM, title="Second")
        retriever = StubRetriever(hits(OTHER_CHECKSUM, CHECKSUM, CHECKSUM, CHECKSUM))

        found = search_papers(retriever, uow, "attention")

        assert [paper.title for paper in found] == ["Second", "First"]

    def test_returns_each_paper_once(self) -> None:
        uow = FakeUnitOfWork()
        uow.papers.add(checksum=CHECKSUM)
        retriever = StubRetriever(hits(CHECKSUM, CHECKSUM, CHECKSUM))

        found = search_papers(retriever, uow, "attention")

        assert len(found) == 1

    def test_stops_at_the_limit(self) -> None:
        uow = FakeUnitOfWork()
        for checksum in (CHECKSUM, OTHER_CHECKSUM, THIRD_CHECKSUM):
            uow.papers.add(checksum=checksum)
        retriever = StubRetriever(hits(CHECKSUM, OTHER_CHECKSUM, THIRD_CHECKSUM))

        found = search_papers(retriever, uow, "attention", limit=2)

        assert len(found) == 2

    def test_carries_the_bibliographic_record(self) -> None:
        uow = FakeUnitOfWork()
        uow.papers.add(checksum=CHECKSUM, title="Attention", authors=("Ada", "Grace"), year=2017)
        retriever = StubRetriever(hits(CHECKSUM))

        paper = search_papers(retriever, uow, "attention")[0]

        assert paper.checksum == CHECKSUM
        assert paper.authors == ("Ada", "Grace")
        assert paper.year == 2017

    def test_skips_a_paper_whose_row_is_missing(self) -> None:
        """Indexed vectors can outlive a deleted row; a half-populated summary
        would give the fan-out nothing to cite the paper by."""
        uow = FakeUnitOfWork()
        uow.papers.add(checksum=CHECKSUM, title="Present")
        retriever = StubRetriever(hits(OTHER_CHECKSUM, CHECKSUM))

        found = search_papers(retriever, uow, "attention")

        assert [paper.title for paper in found] == ["Present"]

    def test_retrieves_nothing_costs_no_transaction(self) -> None:
        uow = FakeUnitOfWork()

        assert search_papers(StubRetriever(()), uow, "attention") == ()
        assert uow.transactions == 0

    def test_reads_every_paper_in_one_transaction(self) -> None:
        uow = FakeUnitOfWork()
        uow.papers.add(checksum=CHECKSUM)
        uow.papers.add(checksum=OTHER_CHECKSUM)
        retriever = StubRetriever(hits(CHECKSUM, OTHER_CHECKSUM))

        search_papers(retriever, uow, "attention")

        assert uow.transactions == 1

    def test_forwards_the_section_filter_and_depth(self) -> None:
        uow = FakeUnitOfWork()
        retriever = StubRetriever(())

        search_papers(
            retriever, uow, "attention", candidate_k=25, sections=[SectionKind.METHODOLOGY]
        )

        assert retriever.calls[0].k == 25
        assert retriever.calls[0].sections == (SectionKind.METHODOLOGY,)

    def test_rejects_a_limit_below_one(self) -> None:
        with pytest.raises(ValueError, match="limit must be at least 1"):
            search_papers(StubRetriever(()), FakeUnitOfWork(), "attention", limit=0)

    def test_rejects_a_candidate_k_below_one(self) -> None:
        with pytest.raises(ValueError, match="candidate_k must be at least 1"):
            search_papers(StubRetriever(()), FakeUnitOfWork(), "attention", candidate_k=0)


class TestFetchPaperMetadata:
    def test_returns_the_record(self) -> None:
        uow = FakeUnitOfWork()
        uow.papers.add(checksum=CHECKSUM, title="Attention", page_count=11)

        paper = fetch_paper_metadata(uow, CHECKSUM)

        assert paper is not None
        assert paper.title == "Attention"
        assert paper.page_count == 11

    def test_an_unknown_checksum_is_none_rather_than_an_error(self) -> None:
        """A citation can name a paper that has since been deleted."""
        assert fetch_paper_metadata(FakeUnitOfWork(), CHECKSUM) is None

    def test_missing_metadata_is_reported_as_missing(self) -> None:
        """Extraction is heuristic; a guessed title cannot be told from a real one."""
        uow = FakeUnitOfWork()
        uow.papers.add(checksum=CHECKSUM, title=None, authors=(), year=None, doi=None)

        paper = fetch_paper_metadata(uow, CHECKSUM)

        assert paper is not None
        assert paper.title is None
        assert paper.authors == ()
        assert paper.year is None
