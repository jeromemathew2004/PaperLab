"""Unit tests for bibliographic metadata extraction."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from core.parser import Page, extract_metadata, parse_sections

TITLE_BLOCK = (
    "Attention Is All You Need\n"
    "Ashish Vaswani, Noam Shazeer, Niki Parmar\n"
    "Google Brain, Mountain View\n"
    "arXiv:1706.03762v5 [cs.CL] 6 Dec 2017\n"
    "Abstract\n"
    "We propose a new simple network architecture, the Transformer, based solely on "
    "attention mechanisms, dispensing with recurrence entirely.\n"
    "Keywords: attention, transformer, sequence modeling\n"
    "1 Introduction\n"
    "Recurrent neural networks have been firmly established as state of the art.\n"
    "doi:10.48550/arXiv.1706.03762"
)


def page(text: str, number: int = 1) -> Page:
    return Page(number=number, text=text)


class TestTitle:
    def test_prefers_the_pdf_info_dictionary(self) -> None:
        metadata = extract_metadata({"/Title": "The Real Title"}, [page(TITLE_BLOCK)])

        assert metadata.title == "The Real Title"

    def test_accepts_already_normalized_keys(self) -> None:
        """PDF backends differ on whether keys carry the leading slash."""
        metadata = extract_metadata({"title": "The Real Title"}, [page(TITLE_BLOCK)])

        assert metadata.title == "The Real Title"

    def test_falls_back_to_page_text_when_info_is_absent(self) -> None:
        metadata = extract_metadata(None, [page(TITLE_BLOCK)])

        assert metadata.title == "Attention Is All You Need"

    @pytest.mark.parametrize(
        "junk",
        [
            "Microsoft Word - draft_v3.doc",
            "untitled",
            "paper.pdf",
            "manuscript.tex",
            "",
            "   ",
        ],
    )
    def test_tool_generated_titles_are_ignored(self, junk: str) -> None:
        metadata = extract_metadata({"/Title": junk}, [page(TITLE_BLOCK)])

        assert metadata.title == "Attention Is All You Need"

    def test_multi_line_titles_are_joined(self) -> None:
        text = (
            "Dense Passage Retrieval for\n"
            "Open-Domain Question Answering\n"
            "Vladimir Karpukhin, Barlas Oguz\n"
            "Abstract\n"
        )

        metadata = extract_metadata(None, [page(text)])

        assert metadata.title == "Dense Passage Retrieval for Open-Domain Question Answering"

    def test_overlong_info_title_is_rejected(self) -> None:
        metadata = extract_metadata({"/Title": "x" * 400}, [page(TITLE_BLOCK)])

        assert metadata.title == "Attention Is All You Need"

    def test_no_title_available_yields_none(self) -> None:
        assert extract_metadata(None, []).title is None


class TestAuthors:
    def test_reads_semicolon_separated_authors_from_info(self) -> None:
        metadata = extract_metadata({"/Author": "Jane Doe; John Roe"}, [])

        assert metadata.authors == ("Jane Doe", "John Roe")

    def test_reads_comma_separated_authors_from_info(self) -> None:
        metadata = extract_metadata({"/Author": "Jane Doe, John Roe and Ada Lovelace"}, [])

        assert metadata.authors == ("Jane Doe", "John Roe", "Ada Lovelace")

    def test_falls_back_to_the_author_line_on_page_one(self) -> None:
        metadata = extract_metadata(None, [page(TITLE_BLOCK)])

        assert metadata.authors == ("Ashish Vaswani", "Noam Shazeer", "Niki Parmar")

    def test_affiliation_lines_are_not_mistaken_for_authors(self) -> None:
        text = "A Study of Retrieval\nUniversity of Somewhere, Department of Computing\nAbstract\n"

        assert extract_metadata(None, [page(text)]).authors == ()

    def test_no_authors_available_yields_empty_tuple(self) -> None:
        assert extract_metadata(None, []).authors == ()


class TestAbstract:
    def test_prefers_the_parsed_abstract_section(self) -> None:
        pages = [page(TITLE_BLOCK)]
        sections = parse_sections(pages)

        metadata = extract_metadata(None, pages, sections)

        assert metadata.abstract is not None
        assert metadata.abstract.startswith("We propose a new simple network architecture")
        assert "Keywords" not in metadata.abstract

    def test_falls_back_to_scanning_page_text(self) -> None:
        metadata = extract_metadata(None, [page(TITLE_BLOCK)])

        assert metadata.abstract is not None
        assert "Transformer" in metadata.abstract

    def test_falls_back_to_the_subject_field(self) -> None:
        subject = "This paper introduces a retrieval-augmented generation benchmark suite."
        metadata = extract_metadata({"/Subject": subject}, [page("No abstract heading here.")])

        assert metadata.abstract == subject

    def test_short_subject_is_not_treated_as_an_abstract(self) -> None:
        metadata = extract_metadata({"/Subject": "RAG"}, [page("Nothing useful.")])

        assert metadata.abstract is None


class TestKeywords:
    def test_reads_keywords_from_info(self) -> None:
        metadata = extract_metadata({"/Keywords": "rag, retrieval; evaluation"}, [])

        assert metadata.keywords == ("rag", "retrieval", "evaluation")

    def test_falls_back_to_a_keywords_line(self) -> None:
        metadata = extract_metadata(None, [page(TITLE_BLOCK)])

        assert metadata.keywords == ("attention", "transformer", "sequence modeling")

    def test_index_terms_is_recognized(self) -> None:
        metadata = extract_metadata(None, [page("Index Terms: neural search, ranking")])

        assert metadata.keywords == ("neural search", "ranking")

    def test_absent_keywords_yield_empty_tuple(self) -> None:
        assert extract_metadata(None, [page("Nothing here.")]).keywords == ()


class TestYear:
    def test_reads_the_publication_year_from_page_one(self) -> None:
        assert extract_metadata(None, [page(TITLE_BLOCK)]).year == 2017

    def test_falls_back_to_the_pdf_creation_date(self) -> None:
        metadata = extract_metadata({"/CreationDate": "D:20240115120000+05'00'"}, [page("Body.")])

        assert metadata.year == 2024

    def test_page_text_wins_over_creation_date(self) -> None:
        """The file may be regenerated long after publication."""
        metadata = extract_metadata({"/CreationDate": "D:20240115120000"}, [page(TITLE_BLOCK)])

        assert metadata.year == 2017

    def test_implausible_years_are_ignored(self) -> None:
        far_future = datetime.now(UTC).year + 50
        metadata = extract_metadata(None, [page(f"Published in {far_future} someday.")])

        assert metadata.year is None

    def test_absent_year_yields_none(self) -> None:
        assert extract_metadata(None, [page("No dates at all.")]).year is None


class TestDoi:
    def test_extracts_a_doi_from_page_text(self) -> None:
        assert extract_metadata(None, [page(TITLE_BLOCK)]).doi == "10.48550/arXiv.1706.03762"

    def test_strips_trailing_sentence_punctuation(self) -> None:
        metadata = extract_metadata(None, [page("See https://doi.org/10.1145/3397271.3401075.")])

        assert metadata.doi == "10.1145/3397271.3401075"

    def test_absent_doi_yields_none(self) -> None:
        assert extract_metadata(None, [page("No identifier here.")]).doi is None


class TestRobustness:
    def test_handles_empty_input_without_raising(self) -> None:
        metadata = extract_metadata(None, [])

        assert metadata.title is None
        assert metadata.authors == ()
        assert metadata.abstract is None

    def test_ignores_null_bytes_in_info_values(self) -> None:
        metadata = extract_metadata({"/Title": "A Clean Title\x00"}, [])

        assert metadata.title == "A Clean Title"
