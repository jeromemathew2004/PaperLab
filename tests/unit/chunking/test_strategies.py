"""Unit tests for what actually differs between chunking strategies.

Shared behaviour (sections, pages, ids) is covered in ``test_chunker.py``; these
tests pin down where each strategy chooses to break text.
"""

from __future__ import annotations

from pathlib import Path

from core.chunking import FixedChunker, RecursiveChunker
from core.parser import Document, Section, SectionKind, TextBlock


def document_of(text: str) -> Document:
    """Wrap ``text`` in a single-section, single-page document."""
    return Document(
        checksum="d" * 64,
        source_path=Path("paper.pdf"),
        pages=(),
        sections=(
            Section(
                kind=SectionKind.RESULTS,
                title="5 Results",
                blocks=(TextBlock(page_number=1, text=text),),
            ),
        ),
    )


class TestRecursiveSeparatorPreference:
    def test_prefers_paragraph_breaks_over_line_breaks(self) -> None:
        text = "Para one line A.\nPara one line B.\n\nPara two line A.\nPara two line B."
        chunks = RecursiveChunker(chunk_size=40, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert not any("\n\n" in chunk.text for chunk in chunks)

    def test_falls_back_to_line_breaks(self) -> None:
        """PDF-derived text rarely has blank lines, so this is the common path."""
        text = "\n".join(f"Line number {i} of the results section." for i in range(6))
        chunks = RecursiveChunker(chunk_size=90, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert all(chunk.text.startswith("Line number") for chunk in chunks)

    def test_falls_back_to_sentence_breaks(self) -> None:
        text = "First claim here. Second claim here. Third claim here. Fourth claim here."
        chunks = RecursiveChunker(chunk_size=40, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert all(chunk.text.endswith(".") for chunk in chunks)

    def test_abbreviations_are_not_treated_as_sentence_ends(self) -> None:
        """The sentence separator requires a space, so "et al. 2017" stays intact."""
        text = "As shown by Vaswani et al. 2017 the encoder stack has six layers."
        chunks = RecursiveChunker(chunk_size=1000, min_chunk_chars=0).chunk(document_of(text))
        assert len(chunks) == 1

    def test_falls_back_to_word_breaks(self) -> None:
        text = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"
        chunks = RecursiveChunker(chunk_size=20, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert all(" " not in chunk.text.strip()[-1] for chunk in chunks)
        assert all(chunk.text in text for chunk in chunks)

    def test_consecutive_separators_do_not_create_empty_chunks(self) -> None:
        text = "First part.\n\n\n\nSecond part.\n\n\n\nThird part."
        chunks = RecursiveChunker(chunk_size=15, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert all(chunk.text.strip() for chunk in chunks)

    def test_custom_separators_are_honoured(self) -> None:
        """A non-whitespace separator stays attached to the piece it terminates."""
        text = "alpha|beta|gamma|delta"
        chunks = RecursiveChunker(
            chunk_size=10, chunk_overlap=0, min_chunk_chars=0, separators=("|",)
        ).chunk(document_of(text))
        assert [chunk.text for chunk in chunks] == ["alpha|", "beta|", "gamma|", "delta"]


class TestFixedChunker:
    def test_cuts_at_exact_widths(self) -> None:
        text = "".join(str(i % 10) for i in range(250))
        chunks = FixedChunker(chunk_size=100, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert [chunk.char_count for chunk in chunks] == [100, 100, 50]

    def test_ignores_word_boundaries(self) -> None:
        """The naive baseline: mid-word cuts are expected, not a bug."""
        text = "alpha beta gamma delta epsilon zeta eta theta"
        chunks = FixedChunker(chunk_size=10, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert chunks[0].text == "alpha beta"
        assert chunks[1].text == "gamma del"  # window edges are trimmed of whitespace

    def test_windows_slide_by_the_overlap(self) -> None:
        text = "".join(str(i % 10) for i in range(300))
        chunks = FixedChunker(chunk_size=100, chunk_overlap=20, min_chunk_chars=0).chunk(
            document_of(text)
        )
        assert chunks[0].text[-20:] == chunks[1].text[:20]

    def test_trailing_whitespace_is_not_padded_into_a_window(self) -> None:
        chunks = FixedChunker(chunk_size=10, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of("abcde     ")
        )
        assert [chunk.text for chunk in chunks] == ["abcde"]

    def test_short_text_yields_one_chunk(self) -> None:
        chunks = FixedChunker(chunk_size=100, chunk_overlap=0, min_chunk_chars=0).chunk(
            document_of("Short text.")
        )
        assert [chunk.text for chunk in chunks] == ["Short text."]
