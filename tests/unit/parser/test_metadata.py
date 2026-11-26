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

    def test_the_file_date_is_not_the_publication_year(self) -> None:
        """It dates the file. One paper here was re-saved in 2014, published in
        2012, and said 2012 three times in the same dictionary — reading
        /ModDate produced a confidently wrong citation."""
        metadata = extract_metadata({"/CreationDate": "D:20240115120000+05'00'"}, [page("Body.")])

        assert metadata.year is None

    def test_a_key_that_claims_publication_is_read(self) -> None:
        assert extract_metadata({"/Published": "2012"}, [page("Body.")]).year == 2012

    def test_page_text_wins_over_the_dictionary(self) -> None:
        """The file may be regenerated long after publication."""
        metadata = extract_metadata({"/Published": "2024"}, [page(TITLE_BLOCK)])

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


class TestAuthorBlocks:
    """Author lists as real papers lay them out.

    Every case here is a layout that lost authors on a paper in
    ``benchmarks/metadata/v1.json``: the block wraps, or it is punctuated with
    spaces rather than commas, or the information dictionary is lying.
    """

    def test_a_junk_author_field_is_rejected(self) -> None:
        """A Word-produced PDF named its nine authors 'Rose' — the account that
        made the file. Junk titles were screened; junk authors were not."""
        metadata = extract_metadata(
            {"/Author": "Rose"},
            [page("Dynamo: A Store\nGiuseppe DeCandia, Deniz Hastorun\nAmazon.com\nAbstract")],
        )

        assert metadata.authors == ("Giuseppe DeCandia", "Deniz Hastorun")

    def test_a_single_name_in_the_dictionary_is_still_trusted(self) -> None:
        """One credible name is an author list; a login name is not."""
        metadata = extract_metadata({"/Author": "Ada Lovelace"}, [page("A Paper\nAbstract")])

        assert metadata.authors == ("Ada Lovelace",)

    def test_the_whole_block_is_read_not_only_its_first_line(self) -> None:
        """Returning at the first line gave five of Bigtable's nine authors —
        a truncated citation that scores as a partial success."""
        block = (
            "Bigtable: A Distributed Storage System\n"
            "Fay Chang, Jeffrey Dean, Sanjay Ghemawat\n"
            "Mike Burrows, Tushar Chandra\n"
            "ffay,jeff@google.com\n"
            "Abstract"
        )

        assert extract_metadata(None, [page(block)]).authors == (
            "Fay Chang",
            "Jeffrey Dean",
            "Sanjay Ghemawat",
            "Mike Burrows",
            "Tushar Chandra",
        )

    def test_a_trailing_and_line_belongs_to_the_block(self) -> None:
        block = (
            "Dynamo: A Store\n"
            "Giuseppe DeCandia, Deniz Hastorun,\n"
            "Alex Pilchin, Peter Vosshall\n"
            "and Werner Vogels\n"
            "Amazon.com\n"
            "ABSTRACT"
        )

        assert extract_metadata(None, [page(block)]).authors[-1] == "Werner Vogels"

    def test_a_company_under_the_block_is_not_read_as_a_name(self) -> None:
        """'Facebook AI' is shaped exactly like a name. What separates it from a
        wrapped list's last line is that nothing said the list continued: the
        line above ended without a comma and this one does not open with 'and'."""
        block = "A Paper\nSewon Min†, Danqi Chen‡\nFacebook AI\nAbstract"

        assert extract_metadata(None, [page(block)]).authors == ("Sewon Min", "Danqi Chen")

    def test_the_block_stops_at_the_affiliation(self) -> None:
        block = "A Paper\nJason Wei, Xuezhi Wang\nGoogle Research, Brain Team\nDenny Zhou\nAbstract"

        assert extract_metadata(None, [page(block)]).authors == ("Jason Wei", "Xuezhi Wang")

    def test_names_separated_only_by_spaces_are_split(self) -> None:
        """Five papers lost their entire author list to this, because the
        comma-based test read the row as more title."""
        block = "A Paper\nJason Wei Xuezhi Wang Dale Schuurmans Maarten Bosma\nGoogle\nAbstract"

        assert extract_metadata(None, [page(block)]).authors == (
            "Jason Wei",
            "Xuezhi Wang",
            "Dale Schuurmans",
            "Maarten Bosma",
        )

    def test_a_middle_initial_keeps_its_name_whole(self) -> None:
        """Fixed pairing splits 'Daniel M. Ziegler' and then mis-groups every
        name after it."""
        block = "A Paper\nRewon Child Aditya Ramesh Daniel M. Ziegler Jeffrey Wu\nOpenAI\nAbstract"

        assert extract_metadata(None, [page(block)]).authors == (
            "Rewon Child",
            "Aditya Ramesh",
            "Daniel M. Ziegler",
            "Jeffrey Wu",
        )

    def test_footnote_markers_delimit_names_where_they_exist(self) -> None:
        block = "A Paper\nTom B. Brown∗ Benjamin Mann∗ Nick Ryder∗\nOpenAI\nAbstract"

        assert extract_metadata(None, [page(block)]).authors == (
            "Tom B. Brown",
            "Benjamin Mann",
            "Nick Ryder",
        )

    def test_an_unusual_marker_still_delimits_a_name(self) -> None:
        """A marker the set does not know makes the name not a name, so the line
        fails the author test and becomes title text — costing two authors and
        lengthening the title by both."""
        block = (
            "A Paper\n"
            "Patrick Lewis†‡, Ethan Perez⋆,\n"
            "†Facebook AI Research;‡University College London\n"
            "Abstract"
        )

        assert extract_metadata(None, [page(block)]).authors == ("Patrick Lewis", "Ethan Perez")

    def test_a_marker_is_not_part_of_a_comma_separated_name(self) -> None:
        block = "A Paper\nSewon Min†, Danqi Chen‡, Wen-tau Yih\nUniversity of Washington\nAbstract"

        assert extract_metadata(None, [page(block)]).authors == (
            "Sewon Min",
            "Danqi Chen",
            "Wen-tau Yih",
        )

    def test_the_space_before_an_initials_period_is_closed(self) -> None:
        """A text layer prints 'Quoc V . Le'."""
        block = "A Paper\nBrian Ichter Fei Xia Ed H. Chi Quoc V . Le\nGoogle\nAbstract"

        assert extract_metadata(None, [page(block)]).authors == (
            "Brian Ichter",
            "Fei Xia",
            "Ed H. Chi",
            "Quoc V. Le",
        )

    def test_a_lowercase_particle_survives_verbatim(self) -> None:
        block = "A Paper\nArthur Mensch, Diego de las Casas, Pierre Stock\nAbstract"

        assert "Diego de las Casas" in extract_metadata(None, [page(block)]).authors

    def test_a_space_separated_row_ends_the_title(self) -> None:
        block = (
            "Chain-of-Thought Prompting Elicits Reasoning\n"
            "in Large Language Models\n"
            "Jason Wei Xuezhi Wang Dale Schuurmans Maarten Bosma\n"
            "Google Research, Brain Team\n"
            "Abstract"
        )

        assert (
            extract_metadata(None, [page(block)]).title
            == "Chain-of-Thought Prompting Elicits Reasoning in Large Language Models"
        )

    def test_a_title_of_capitalized_words_is_not_an_author_row(self) -> None:
        """'Attention Is All You Need' is four name-shaped tokens."""
        assert extract_metadata(None, [page(TITLE_BLOCK)]).title == "Attention Is All You Need"


class TestVenue:
    def test_a_page_number_after_the_year_is_dropped(self) -> None:
        block = "Bigtable\nAbstract\nBody.\nTo appear in OSDI 2006 1"

        assert extract_metadata(None, [page(block)]).venue == "To appear in OSDI 2006"

    def test_a_closing_bracket_after_the_year_is_kept(self) -> None:
        block = (
            "A Paper\nAbstract\n"
            "31st Conference on Neural Information Processing Systems (NIPS 2017), Long Beach."
        )

        assert (
            extract_metadata(None, [page(block)]).venue
            == "31st Conference on Neural Information Processing Systems (NIPS 2017)"
        )

    def test_a_conference_acronym_footer_is_the_venue(self) -> None:
        """ACM prints it above the copyright line, which a venue scanner reading
        prose markers alone would take instead."""
        block = (
            "Dynamo\nAbstract\n"
            "SOSP’07, October 14–17, 2007, Stevenson, Washington, USA.\n"
            "Copyright 2007 ACM 978-1-59593-591-5/07/0010...$5.00."
        )

        assert extract_metadata(None, [page(block)]).venue == "SOSP’07"

    def test_a_venue_named_only_in_the_subject_field_is_read(self) -> None:
        metadata = extract_metadata(
            {"/Subject": "2016 IEEE Conference on Computer Vision and Pattern Recognition"},
            [page("Deep Residual Learning\nAbstract\nBody.")],
        )

        assert metadata.venue == "2016 IEEE Conference on Computer Vision and Pattern Recognition"
        assert metadata.year == 2016

    def test_a_subject_holding_an_abstract_is_not_a_venue(self) -> None:
        """Most publishers put the abstract there."""
        subject = (
            "We present a method that was evaluated at a conference on nothing in particular, "
            "and it works well across a wide range of tasks and datasets, as we show below "
            "in considerable detail over many pages of careful and repetitive evaluation."
        )

        assert extract_metadata({"/Subject": subject}, [page("A Paper\nAbstract")]).venue is None

    def test_the_page_wins_over_the_subject_field(self) -> None:
        metadata = extract_metadata(
            {"/Subject": "2016 IEEE Conference on Computer Vision and Pattern Recognition"},
            [page("A Paper\nAbstract\nProceedings of NAACL-HLT 2019, pages 4171-4186")],
        )

        assert metadata.venue == "Proceedings of NAACL-HLT 2019"


class TestArxivStamps:
    def test_an_arxiv_identifier_is_not_a_year(self) -> None:
        """arXiv:2004.04906 is April 2020. Read as a year it is fifteen years
        wrong, and it hit three papers in the corpus."""
        block = "A Paper\nAbstract\narXiv:2004.04906v3  [cs.CL]  30 Sep 2020"

        assert extract_metadata(None, [page(block)]).year == 2020

    def test_a_venue_line_still_wins_over_the_stamp(self) -> None:
        """The stamp dates that upload, not the work."""
        block = (
            "A Paper\nAbstract\n"
            "36th Conference on Neural Information Processing Systems (NeurIPS 2022).\n"
            "arXiv:2201.11903v6  [cs.CL]  10 Jan 2023"
        )

        assert extract_metadata(None, [page(block)]).year == 2022
