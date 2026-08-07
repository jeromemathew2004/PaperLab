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


class TestRealFrontMatter:
    """Regressions from two papers in the corpus, transcribed from their page one.

    Both defects reached user-facing output: a comparison referred to "the
    untitled 2014 paper", meaning the 2017 Transformer paper. Synthetic fixtures
    had missed both, because the shapes that break the heuristics are exactly the
    publisher furniture nobody thinks to invent.
    """

    TRANSFORMER = (
        "Provided proper attribution is provided, Google hereby grants permission to\n"
        "reproduce the tables and figures in this paper solely for use in journalistic or\n"
        "scholarly works.\n"
        "Attention Is All You Need\n"
        "Ashish Vaswani∗\n"
        "Google Brain\n"
        "avaswani@google.com\n"
        "Noam Shazeer∗\n"
        "Google Brain\n"
        "noam@google.com\n"
        "Aidan N. Gomez∗ †\n"
        "University of Toronto\n"
        "aidan@cs.toronto.edu\n"
        "Łukasz Kaiser∗\n"
        "Google Brain\n"
        "lukaszkaiser@google.com\n"
        "Abstract\n"
        "The dominant sequence transduction models are based on complex recurrent or "
        "convolutional neural networks.\n"
        "Our model achieves 28.4 BLEU on the WMT 2014 English-to-German task.\n"
        "31st Conference on Neural Information Processing Systems (NIPS 2017), "
        "Long Beach, CA, USA.\n"
        "arXiv:1706.03762v7  [cs.CL]  2 Aug 2023"
    )

    BERT = (
        "Proceedings of NAACL-HLT 2019, pages 4171–4186\n"
        "Minneapolis, Minnesota, June 2 - June 7, 2019. c⃝2019 Association for "
        "Computational Linguistics\n"
        "4171\n"
        "BERT: Pre-training of Deep Bidirectional Transformers for\n"
        "Language Understanding\n"
        "Jacob Devlin, Ming-Wei Chang, Kenton Lee, Kristina Toutanova\n"
        "Google AI Language\n"
        "{jacobdevlin,mingweichang,kentonl,kristout}@google.com"
    )

    def test_a_permission_notice_does_not_hide_the_title(self) -> None:
        """Three lines of publisher boilerplate sit above this title, and only the
        first names a publisher — the scan used to stop on it and collect nothing."""
        assert extract_metadata(None, [page(self.TRANSFORMER)]).title == "Attention Is All You Need"

    def test_a_proceedings_header_does_not_hide_the_title(self) -> None:
        """Header, copyright line and a bare page number, then the real title."""
        metadata = extract_metadata(None, [page(self.BERT)])

        assert metadata.title == (
            "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding"
        )

    def test_the_title_stops_at_a_footnote_marked_author(self) -> None:
        """One author per line defeats the two-names-on-a-line rule; the marker
        is what makes a single name safe to recognise."""
        title = extract_metadata(None, [page(self.TRANSFORMER)]).title

        assert title is not None
        assert "Vaswani" not in title

    def test_a_two_word_title_continuation_is_not_read_as_an_author(self) -> None:
        """'Language Understanding' is name-shaped but carries no marker."""
        title = extract_metadata(None, [page(self.BERT)]).title

        assert title is not None
        assert title.endswith("Language Understanding")

    def test_a_dataset_year_in_the_abstract_is_not_the_publication_year(self) -> None:
        """'WMT 2014' appears thirty lines above 'NIPS 2017'. Reading the first
        year on the page is how this paper came to be dated 2014."""
        assert extract_metadata(None, [page(self.TRANSFORMER)]).year == 2017

    def test_a_venue_line_beats_the_arxiv_stamp(self) -> None:
        """The stamp dates this upload — revision seven, in 2023 — not the work."""
        assert extract_metadata(None, [page(self.TRANSFORMER)]).year != 2023

    def test_the_proceedings_year_is_read(self) -> None:
        assert extract_metadata(None, [page(self.BERT)]).year == 2019

    def test_a_citation_year_is_never_taken(self) -> None:
        """Reference years litter page one and are never the publication year."""
        body = (
            "Some Paper Title Goes Here\n"
            "Following work by Bahdanau et al. (2014) and Peters et al. (2018), we...\n"
        )

        assert extract_metadata(None, [page(body)]).year is None

    def test_authors_set_one_per_line_are_all_found(self) -> None:
        """This paper has no author line at all — each name sits alone above its
        affiliation, which the two-names-on-a-line rule cannot see."""
        authors = extract_metadata(None, [page(self.TRANSFORMER)]).authors

        assert authors == (
            "Ashish Vaswani",
            "Noam Shazeer",
            "Aidan N. Gomez",
            "Łukasz Kaiser",
        )

    def test_a_non_ascii_name_is_not_dropped(self) -> None:
        """'Ł' is not in [A-Z], which silently lost Łukasz Kaiser."""
        assert "Łukasz Kaiser" in extract_metadata(None, [page(self.TRANSFORMER)]).authors

    def test_an_affiliation_is_not_mistaken_for_an_author(self) -> None:
        """'Google Brain' is shaped exactly like a name and is followed by an
        e-mail, so layout alone would admit it."""
        authors = extract_metadata(None, [page(self.TRANSFORMER)]).authors

        assert "Google Brain" not in authors
        assert not any("@" in author for author in authors)

    def test_the_title_is_not_collected_as_an_author(self) -> None:
        assert (
            "Attention Is All You Need"
            not in extract_metadata(None, [page(self.TRANSFORMER)]).authors
        )

    def test_a_single_line_author_list_still_wins(self) -> None:
        """The unambiguous form must keep taking precedence over the column."""
        authors = extract_metadata(None, [page(self.BERT)]).authors

        assert authors == ("Jacob Devlin", "Ming-Wei Chang", "Kenton Lee", "Kristina Toutanova")

    def test_prose_below_the_abstract_yields_no_authors(self) -> None:
        """Name-shaped lines mean something else entirely once the body starts."""
        body = "A Title Here\nAbstract\nDeep Learning\nMachine Translation\nuni@example.edu\n"

        assert extract_metadata(None, [page(body)]).authors == ()

    def test_the_venue_drops_the_trailing_address(self) -> None:
        metadata = extract_metadata(None, [page(self.TRANSFORMER)])

        assert metadata.venue == (
            "31st Conference on Neural Information Processing Systems (NIPS 2017)"
        )

    def test_the_venue_drops_the_page_range(self) -> None:
        assert extract_metadata(None, [page(self.BERT)]).venue == "Proceedings of NAACL-HLT 2019"

    def test_a_paper_stating_no_venue_reports_none(self) -> None:
        assert extract_metadata(None, [page("A Title\nSome body text.\n")]).venue is None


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
