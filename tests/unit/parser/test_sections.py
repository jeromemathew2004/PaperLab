"""Unit tests for section parsing and heading classification."""

from __future__ import annotations

import pytest

from core.parser import Page, SectionKind, classify_heading, parse_sections


def pages(*page_texts: str) -> list[Page]:
    """Build 1-indexed pages from block strings."""
    return [Page(number=i, text=text) for i, text in enumerate(page_texts, start=1)]


class TestClassifyHeading:
    @pytest.mark.parametrize(
        ("heading", "expected"),
        [
            ("Abstract", SectionKind.ABSTRACT),
            ("1 Introduction", SectionKind.INTRODUCTION),
            ("2. Related Work", SectionKind.RELATED_WORK),
            ("II. Background", SectionKind.RELATED_WORK),
            ("3 Methodology", SectionKind.METHODOLOGY),
            ("3 Model Architecture", SectionKind.METHODOLOGY),
            ("4 Experimental Setup", SectionKind.METHODOLOGY),
            ("5 Results", SectionKind.RESULTS),
            ("6 Evaluation", SectionKind.RESULTS),
            ("7 Discussion", SectionKind.DISCUSSION),
            ("8 Limitations", SectionKind.DISCUSSION),
            ("9 Conclusion", SectionKind.CONCLUSION),
            ("Conclusions and Future Work", SectionKind.CONCLUSION),
            ("References", SectionKind.REFERENCES),
            ("Bibliography", SectionKind.REFERENCES),
            ("Appendix A", SectionKind.APPENDIX),
            ("Acknowledgements", SectionKind.ACKNOWLEDGEMENTS),
        ],
    )
    def test_known_headings_map_to_kinds(self, heading: str, expected: SectionKind) -> None:
        assert classify_heading(heading) is expected

    def test_classification_is_case_insensitive(self) -> None:
        assert classify_heading("INTRODUCTION") is SectionKind.INTRODUCTION

    def test_unknown_heading_falls_back_to_other(self) -> None:
        assert classify_heading("4 Positional Encoding") is SectionKind.OTHER

    def test_empty_heading_is_other(self) -> None:
        assert classify_heading("   ") is SectionKind.OTHER

    def test_conclusion_wins_over_future_work(self) -> None:
        """Probe order matters: this heading contains cues for two kinds."""
        assert classify_heading("6 Conclusion and Future Work") is SectionKind.CONCLUSION


class TestParseSections:
    def test_splits_at_headings(self) -> None:
        sections = parse_sections(
            pages(
                "Abstract\nWe study retrieval.\n1 Introduction\nRetrieval matters.",
            )
        )

        assert [s.kind for s in sections] == [SectionKind.ABSTRACT, SectionKind.INTRODUCTION]

    def test_text_before_the_first_heading_becomes_front_matter(self) -> None:
        sections = parse_sections(
            pages("A Title\nJane Doe, John Roe\nAbstract\nWe study retrieval.")
        )

        assert sections[0].kind is SectionKind.FRONT_MATTER
        assert "A Title" in sections[0].text
        assert "Jane Doe" in sections[0].text

    def test_preserves_the_original_heading_text(self) -> None:
        sections = parse_sections(pages("3.1 Encoder and Decoder Stacks\nSix layers."))

        assert sections[-1].title == "3.1 Encoder and Decoder Stacks"

    def test_section_spanning_pages_keeps_per_page_blocks(self) -> None:
        """Page attribution must survive a section that crosses a page break."""
        sections = parse_sections(
            pages(
                "2 Background\nEarlier work explored convolution.",
                "It did not scale to long sequences.",
            )
        )

        background = sections[-1]
        assert [block.page_number for block in background.blocks] == [1, 2]
        assert background.start_page == 1
        assert background.end_page == 2

    def test_section_text_joins_blocks_in_reading_order(self) -> None:
        sections = parse_sections(pages("1 Introduction\nFirst.", "Second."))

        assert sections[-1].text == "First.\nSecond."

    def test_document_with_no_headings_returns_a_single_body_section(self) -> None:
        sections = parse_sections(pages("Just some prose without any headings at all."))

        assert len(sections) == 1
        assert sections[0].kind is SectionKind.OTHER
        assert sections[0].title == "Body"

    def test_empty_input_returns_no_sections(self) -> None:
        assert parse_sections([]) == ()

    def test_pages_with_no_text_produce_no_sections(self) -> None:
        assert parse_sections(pages("", "   \n  ")) == ()

    def test_blank_lines_are_dropped(self) -> None:
        sections = parse_sections(pages("1 Introduction\n\n\nOne line only.\n\n"))

        assert sections[-1].text == "One line only."


class TestHeadingFalsePositives:
    """A false heading fragments a section, so detection stays conservative."""

    @pytest.mark.parametrize(
        "line",
        [
            "The results show a clear improvement.",  # ends in a period
            "In 2017 the introduction of transformers changed the field entirely and more.",
            "we then evaluate the results on three benchmarks",  # lowercase start, long
        ],
    )
    def test_body_lines_are_not_headings(self, line: str) -> None:
        sections = parse_sections(pages(f"1 Introduction\n{line}"))

        assert len(sections) == 1
        assert line in sections[0].text

    def test_a_year_at_line_start_is_not_a_section_number(self) -> None:
        sections = parse_sections(pages("1 Introduction\n2017 Transformers were introduced"))

        assert len(sections) == 1

    def test_long_lines_are_never_headings(self) -> None:
        long_line = "Results " * 20
        sections = parse_sections(pages(f"1 Introduction\n{long_line.strip()}"))

        assert len(sections) == 1

    def test_unnumbered_unknown_heading_is_not_a_heading(self) -> None:
        """Only numbered or recognized headings split a section."""
        sections = parse_sections(pages("1 Introduction\nPositional Encoding\nSome prose."))

        assert len(sections) == 1
        assert "Positional Encoding" in sections[0].text
