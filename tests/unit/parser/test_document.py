"""Unit tests for the document data model."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.parser import Document, Page, PaperMetadata, Section, SectionKind, TextBlock


class TestPage:
    def test_page_numbers_are_one_indexed(self) -> None:
        with pytest.raises(ValueError, match="1-indexed"):
            Page(number=0, text="body")

    def test_valid_page_is_accepted(self) -> None:
        assert Page(number=1, text="body").number == 1


class TestSection:
    def test_text_joins_blocks_in_order(self) -> None:
        section = Section(
            kind=SectionKind.RESULTS,
            title="4 Results",
            blocks=(TextBlock(3, "First."), TextBlock(4, "Second.")),
        )

        assert section.text == "First.\nSecond."

    def test_page_span_reflects_first_and_last_block(self) -> None:
        section = Section(
            kind=SectionKind.RESULTS,
            title="4 Results",
            blocks=(TextBlock(3, "First."), TextBlock(4, "Second.")),
        )

        assert (section.start_page, section.end_page) == (3, 4)

    def test_empty_section_has_no_page_span(self) -> None:
        section = Section(kind=SectionKind.OTHER, title="Empty")

        assert section.start_page is None
        assert section.end_page is None
        assert section.text == ""


class TestDocument:
    @pytest.fixture
    def document(self) -> Document:
        return Document(
            checksum="abc123",
            source_path=Path("paper.pdf"),
            pages=(Page(1, "page one"), Page(2, "page two")),
            sections=(
                Section(SectionKind.ABSTRACT, "Abstract", (TextBlock(1, "We propose."),)),
                Section(SectionKind.RESULTS, "4 Results", (TextBlock(2, "It works."),)),
            ),
        )

    def test_page_count_matches_pages(self, document: Document) -> None:
        assert document.page_count == 2

    def test_full_text_joins_pages_in_order(self, document: Document) -> None:
        assert document.full_text == "page one\npage two"

    def test_section_lookup_by_kind(self, document: Document) -> None:
        abstract = document.section(SectionKind.ABSTRACT)

        assert abstract is not None
        assert abstract.text == "We propose."

    def test_section_lookup_returns_none_when_absent(self, document: Document) -> None:
        assert document.section(SectionKind.APPENDIX) is None

    def test_metadata_defaults_to_empty(self, document: Document) -> None:
        assert document.metadata == PaperMetadata()

    def test_document_is_immutable(self, document: Document) -> None:
        """The parsed document is shared across pipeline stages."""
        with pytest.raises(AttributeError):
            document.checksum = "tampered"  # type: ignore[misc]
