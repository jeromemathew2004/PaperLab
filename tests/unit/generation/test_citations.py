"""Unit tests for context rendering and citation resolution.

These two functions are inverses across the model call: :func:`render_context`
assigns each passage a number, the model cites those numbers, and
:func:`extract_citations` resolves them back. The tests that matter are the ones
where the model misbehaves -- inventing a number, repeating one, citing zero --
because that is the whole reason resolution is deterministic rather than
generative.
"""

from __future__ import annotations

import pytest

from core.chunking.chunk import Chunk, make_chunk_id
from core.generation.citations import extract_citations, render_context
from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult

CHECKSUM = "a" * 64


def passages(*texts: str) -> tuple[SearchResult, ...]:
    return tuple(
        SearchResult(
            chunk=Chunk(
                id=make_chunk_id(CHECKSUM, i),
                document_checksum=CHECKSUM,
                index=i,
                text=text,
                page_number=i + 1,
                section=SectionKind.METHODOLOGY,
                section_title="Methods",
            ),
            score=1.0 - i / 10,
        )
        for i, text in enumerate(texts)
    )


class TestRenderContext:
    def test_numbers_passages_from_one(self) -> None:
        """1-based because the model is asked to cite [1], not [0]."""
        rendered = render_context(passages("alpha", "beta"))
        assert "[1]" in rendered
        assert "[2]" in rendered
        assert "[0]" not in rendered

    def test_carries_page_and_section(self) -> None:
        """So a reader checking a citation has somewhere to look, and the model
        can weigh a methods passage differently from a conclusion."""
        assert "(page 1, methodology)" in render_context(passages("alpha"))

    def test_includes_the_passage_text(self) -> None:
        assert "alpha" in render_context(passages("alpha"))

    def test_preserves_the_given_order(self) -> None:
        rendered = render_context(passages("first", "second"))
        assert rendered.index("first") < rendered.index("second")

    def test_no_passages_renders_empty(self) -> None:
        assert render_context(()) == ""


class TestExtractCitations:
    def test_resolves_a_marker_to_its_passage(self) -> None:
        results = passages("alpha", "beta")
        (citation,) = extract_citations("As shown in [2].", results)
        assert citation.marker == 2
        assert citation.chunk is results[1].chunk

    def test_orders_by_first_appearance(self) -> None:
        """A rendered reference list should read in the order a reader meets it."""
        cited = extract_citations("First [3], then [1], then [2].", passages("a", "b", "c"))
        assert [c.marker for c in cited] == [3, 1, 2]

    def test_repeated_markers_yield_one_citation(self) -> None:
        cited = extract_citations("[1] and again [1].", passages("a", "b"))
        assert [c.marker for c in cited] == [1]

    def test_consecutive_markers_are_separate(self) -> None:
        """The prompt asks for [1][2] rather than [1, 2]."""
        cited = extract_citations("Both agree [1][2].", passages("a", "b"))
        assert [c.marker for c in cited] == [1, 2]

    def test_an_invented_marker_is_dropped(self) -> None:
        """Small models invent references. Pointing the reader at an arbitrary
        chunk would be an authoritative-looking wrong citation -- worse than
        none. The text still shows [7]; no reference appears for it."""
        assert extract_citations("As shown in [7].", passages("a", "b")) == ()

    def test_a_real_marker_survives_alongside_an_invented_one(self) -> None:
        cited = extract_citations("[1] and [9].", passages("a", "b"))
        assert [c.marker for c in cited] == [1]

    @pytest.mark.parametrize("text", ["No citations here.", "", "See figure 2."])
    def test_uncited_text_yields_nothing(self, text: str) -> None:
        assert extract_citations(text, passages("a")) == ()

    def test_a_year_is_not_read_as_a_citation(self) -> None:
        """The pattern is bounded to three digits so [2024] cannot resolve."""
        assert extract_citations("Vaswani et al. [2024] showed.", passages(*"abc" * 40)) == ()

    def test_zero_is_not_a_valid_marker(self) -> None:
        assert extract_citations("See [0].", passages("a")) == ()

    def test_no_passages_means_no_citations(self) -> None:
        """A model citing [1] when it was given nothing cited nothing real."""
        assert extract_citations("As shown in [1].", ()) == ()

    def test_citation_exposes_provenance_without_a_database(self) -> None:
        (citation,) = extract_citations("[1]", passages("alpha"))
        assert citation.page_number == 1
        assert citation.document_checksum == CHECKSUM

    def test_a_full_width_lenticular_bracket_still_resolves(self) -> None:
        """Observed live: a heavy-tier model answered with `【`5`】`
        instead of the ASCII brackets prompts/qa.yaml asks for, and the
        citation was silently dropped even though the model clearly intended
        one. CJK-style brackets are a documented quirk of heavily
        multilingual-pretrained models, not something a prompt alone reliably
        prevents."""
        cited = extract_citations("Uses 16 heads【5】.", passages(*"abcde"))
        assert [c.marker for c in cited] == [5]
