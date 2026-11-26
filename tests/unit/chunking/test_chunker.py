"""Unit tests for the shared chunking machinery: sizing, overlap, provenance.

These exercise :class:`RecursiveChunker` because it is the v1 default, but the
behaviour under test (section isolation, page attribution, tail merging, id
assignment) lives in :class:`SpanChunker` and is shared by every strategy.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from core import registry
from core.chunking import (
    Chunk,
    Chunker,
    FixedChunker,
    RecursiveChunker,
    Span,
    SpanChunker,
    make_chunk_id,
)
from core.parser import Document, PdfLoader, Section, SectionKind, TextBlock

CHECKSUM = "c" * 64


def make_section(
    kind: SectionKind = SectionKind.INTRODUCTION,
    title: str = "1 Introduction",
    *blocks: tuple[int, str],
) -> Section:
    """Build a section from ``(page_number, text)`` pairs."""
    return Section(
        kind=kind,
        title=title,
        blocks=tuple(TextBlock(page_number=page, text=text) for page, text in blocks),
    )


def make_document(*sections: Section, checksum: str = CHECKSUM) -> Document:
    """A document carrying only what chunking reads: checksum and sections."""
    return Document(
        checksum=checksum,
        source_path=Path("paper.pdf"),
        pages=(),
        sections=sections,
    )


def sentences(count: int, word: str = "retrieval") -> str:
    """Deterministic prose long enough to force multiple chunks."""
    return "\n".join(f"Sentence {i} about {word} in dense passage search." for i in range(count))


class TestChunkSizing:
    def test_short_section_yields_one_chunk(self) -> None:
        document = make_document(make_section(SectionKind.ABSTRACT, "Abstract", (1, "Short.")))
        chunks = RecursiveChunker(min_chunk_chars=0).chunk(document)
        assert len(chunks) == 1
        assert chunks[0].text == "Short."

    def test_long_section_is_split_within_the_size_budget(self) -> None:
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, sentences(60))))
        chunker = RecursiveChunker(chunk_size=200, chunk_overlap=40)
        chunks = chunker.chunk(document)
        assert len(chunks) > 1
        # The tail-merge rule is the one sanctioned way to exceed chunk_size.
        assert all(chunk.char_count <= 200 + chunker.min_chunk_chars for chunk in chunks)

    def test_chunks_carry_verbatim_source_text(self) -> None:
        body = sentences(40)
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, body)))
        chunks = RecursiveChunker(chunk_size=200, chunk_overlap=40).chunk(document)
        assert all(chunk.text in body for chunk in chunks)

    def test_no_text_is_lost(self) -> None:
        """Every line of the source must survive into at least one chunk."""
        body = sentences(40)
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, body)))
        chunks = RecursiveChunker(chunk_size=200, chunk_overlap=40).chunk(document)
        for line in body.splitlines():
            assert any(line in chunk.text for chunk in chunks), line

    def test_consecutive_chunks_overlap(self) -> None:
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, sentences(40))))
        chunks = RecursiveChunker(chunk_size=300, chunk_overlap=100).chunk(document)
        assert len(chunks) > 1
        tail = chunks[0].text[-50:]
        assert tail in chunks[1].text

    def test_zero_overlap_produces_disjoint_chunks(self) -> None:
        body = sentences(40)
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, body)))
        chunks = RecursiveChunker(chunk_size=300, chunk_overlap=0).chunk(document)
        assert len(chunks) > 1
        # Repeated context would push the total above the source length.
        assert sum(chunk.char_count for chunk in chunks) <= len(body)

    def test_short_trailing_chunk_is_merged_into_its_predecessor(self) -> None:
        """A section that divides unevenly must not leave a runt fragment."""
        body = "A" * 200 + "\n" + "B" * 20
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, body)))
        chunks = RecursiveChunker(chunk_size=200, chunk_overlap=0, min_chunk_chars=50).chunk(
            document
        )
        assert len(chunks) == 1
        assert chunks[-1].text.endswith("B" * 20)

    def test_short_trailing_chunk_is_kept_when_the_threshold_is_disabled(self) -> None:
        body = "A" * 200 + "\n" + "B" * 20
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, body)))
        chunks = RecursiveChunker(chunk_size=200, chunk_overlap=0, min_chunk_chars=0).chunk(
            document
        )
        assert len(chunks) == 2
        assert chunks[-1].text == "B" * 20

    def test_word_longer_than_chunk_size_is_hard_split(self) -> None:
        """The last resort: no separator exists, so cut mid-token."""
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, "X" * 250)))
        chunks = RecursiveChunker(chunk_size=100, chunk_overlap=0, min_chunk_chars=0).chunk(
            document
        )
        assert [chunk.char_count for chunk in chunks] == [100, 100, 50]


class TestSectionBoundaries:
    def test_sections_are_never_merged_into_one_chunk(self) -> None:
        """A chunk citing two sections at once could not be attributed."""
        document = make_document(
            make_section(SectionKind.ABSTRACT, "Abstract", (1, "Abstract text.")),
            make_section(SectionKind.INTRODUCTION, "1 Introduction", (1, "Intro text.")),
        )
        chunks = RecursiveChunker(chunk_size=1000, min_chunk_chars=0).chunk(document)
        assert [chunk.section for chunk in chunks] == [
            SectionKind.ABSTRACT,
            SectionKind.INTRODUCTION,
        ]

    def test_references_are_skipped_by_default(self) -> None:
        document = make_document(
            make_section(SectionKind.INTRODUCTION, "1 Introduction", (1, "Intro text.")),
            make_section(SectionKind.REFERENCES, "References", (9, "[1] Vaswani et al. 2017.")),
        )
        chunks = RecursiveChunker(min_chunk_chars=0).chunk(document)
        assert [chunk.section for chunk in chunks] == [SectionKind.INTRODUCTION]

    def test_skip_sections_is_configurable(self) -> None:
        document = make_document(
            make_section(SectionKind.INTRODUCTION, "1 Introduction", (1, "Intro text.")),
            make_section(SectionKind.REFERENCES, "References", (9, "[1] Vaswani et al. 2017.")),
        )
        chunker = RecursiveChunker(skip_sections=frozenset(), min_chunk_chars=0)
        assert len(chunker.chunk(document)) == 2

    def test_whitespace_only_section_yields_nothing(self) -> None:
        document = make_document(make_section(SectionKind.OTHER, "Body", (1, "   \n  ")))
        assert RecursiveChunker().chunk(document) == ()

    def test_document_without_sections_yields_nothing(self) -> None:
        assert RecursiveChunker().chunk(make_document()) == ()

    def test_section_title_is_preserved_for_display(self) -> None:
        document = make_document(
            make_section(SectionKind.METHODOLOGY, "3 Model Architecture", (4, "We use attention."))
        )
        chunks = RecursiveChunker(min_chunk_chars=0).chunk(document)
        assert chunks[0].section_title == "3 Model Architecture"


class TestPageAttribution:
    def test_chunk_records_the_page_it_starts_on(self) -> None:
        document = make_document(
            make_section(SectionKind.METHODOLOGY, "3 Method", (4, "Page four text."))
        )
        chunks = RecursiveChunker(min_chunk_chars=0).chunk(document)
        assert chunks[0].page_number == 4

    def test_section_spanning_pages_attributes_each_chunk_to_its_own_page(self) -> None:
        """The whole point of the block-level page map: no approximating."""
        document = make_document(
            make_section(
                SectionKind.RESULTS,
                "5 Results",
                (2, sentences(20, "recall")),
                (3, sentences(20, "precision")),
            )
        )
        chunks = RecursiveChunker(chunk_size=200, chunk_overlap=0, min_chunk_chars=0).chunk(
            document
        )
        pages = {chunk.page_number for chunk in chunks}
        assert pages == {2, 3}
        for chunk in chunks:
            expected = "recall" if chunk.page_number == 2 else "precision"
            assert chunk.text.startswith("Sentence") and expected in chunk.text

    def test_pages_are_non_decreasing_in_reading_order(self) -> None:
        document = make_document(
            make_section(
                SectionKind.RESULTS,
                "5 Results",
                (2, sentences(15)),
                (3, sentences(15)),
                (4, sentences(15)),
            )
        )
        chunks = RecursiveChunker(chunk_size=250, chunk_overlap=50).chunk(document)
        pages = [chunk.page_number for chunk in chunks]
        assert pages == sorted(pages)


class TestChunkIdentity:
    def test_indices_are_contiguous_across_sections(self) -> None:
        document = make_document(
            make_section(SectionKind.ABSTRACT, "Abstract", (1, sentences(10))),
            make_section(SectionKind.INTRODUCTION, "1 Introduction", (1, sentences(10))),
        )
        chunks = RecursiveChunker(chunk_size=200, chunk_overlap=0).chunk(document)
        assert [chunk.index for chunk in chunks] == list(range(len(chunks)))

    def test_ids_are_unique(self) -> None:
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, sentences(30))))
        chunks = RecursiveChunker(chunk_size=200).chunk(document)
        assert len({chunk.id for chunk in chunks}) == len(chunks)

    def test_ids_are_stable_across_runs(self) -> None:
        """Re-ingesting an unchanged paper must upsert, not duplicate."""
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, sentences(30))))
        first = RecursiveChunker(chunk_size=200).chunk(document)
        second = RecursiveChunker(chunk_size=200).chunk(document)
        assert [chunk.id for chunk in first] == [chunk.id for chunk in second]

    def test_ids_derive_from_the_document_checksum(self) -> None:
        document = make_document(make_section(SectionKind.ABSTRACT, "Abstract", (1, "Text.")))
        chunks = RecursiveChunker(min_chunk_chars=0).chunk(document)
        assert chunks[0].id == make_chunk_id(CHECKSUM, 0)

    def test_chunks_of_different_papers_do_not_collide(self) -> None:
        section = make_section(SectionKind.ABSTRACT, "Abstract", (1, "Text."))
        chunker = RecursiveChunker(min_chunk_chars=0)
        first = chunker.chunk(make_document(section, checksum="a" * 64))
        second = chunker.chunk(make_document(section, checksum="b" * 64))
        assert first[0].id != second[0].id

    def test_every_chunk_links_back_to_its_document(self) -> None:
        document = make_document(make_section(SectionKind.RESULTS, "5 Results", (1, sentences(30))))
        chunks = RecursiveChunker(chunk_size=200).chunk(document)
        assert all(chunk.document_checksum == CHECKSUM for chunk in chunks)


class TestConstructorValidation:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"chunk_size": 0}, "chunk_size must be positive"),
            ({"chunk_size": -1}, "chunk_size must be positive"),
            ({"chunk_overlap": -1}, "chunk_overlap must not be negative"),
            ({"chunk_size": 100, "chunk_overlap": 100}, "must be smaller than chunk_size"),
            ({"chunk_size": 100, "chunk_overlap": 200}, "must be smaller than chunk_size"),
            ({"min_chunk_chars": -1}, "min_chunk_chars must not be negative"),
        ],
    )
    def test_invalid_sizes_are_rejected(self, kwargs: dict[str, Any], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            RecursiveChunker(**kwargs)

    def test_empty_separator_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            RecursiveChunker(separators=("\n", ""))


class TestRegistration:
    def test_strategies_resolve_by_config_name(self) -> None:
        assert registry.get("chunking", "recursive") is RecursiveChunker
        assert registry.get("chunking", "fixed") is FixedChunker

    def test_both_strategies_are_advertised(self) -> None:
        assert set(registry.available("chunking")) >= {"fixed", "recursive"}


class TestExtensibility:
    def test_a_custom_strategy_only_has_to_implement_split(self) -> None:
        """The interface's promise: page mapping and ids come for free."""

        class LineChunker(SpanChunker):
            def split(self, text: str) -> list[Span]:
                spans: list[Span] = []
                cursor = 0
                for line in text.split("\n"):
                    spans.append((cursor, cursor + len(line)))
                    cursor += len(line) + 1
                return spans

        document = make_document(
            make_section(SectionKind.RESULTS, "5 Results", (7, "First line.\nSecond line."))
        )
        chunks = LineChunker(min_chunk_chars=0).chunk(document)
        assert [chunk.text for chunk in chunks] == ["First line.", "Second line."]
        assert all(chunk.page_number == 7 for chunk in chunks)

    def test_chunker_cannot_be_instantiated_directly(self) -> None:
        with pytest.raises(TypeError):
            Chunker()  # type: ignore[abstract]


class TestRealDocument:
    def test_chunks_a_parsed_pdf_end_to_end(self, loader: PdfLoader, paper_pdf: Path) -> None:
        """The seam that matters: parser output feeds chunking unmodified."""
        document = loader.load(paper_pdf)
        chunks: tuple[Chunk, ...] = RecursiveChunker(chunk_size=400, chunk_overlap=80).chunk(
            document
        )
        assert chunks
        assert all(chunk.text.strip() for chunk in chunks)
        assert all(chunk.page_number >= 1 for chunk in chunks)
        assert all(chunk.document_checksum == document.checksum for chunk in chunks)
        assert SectionKind.REFERENCES not in {chunk.section for chunk in chunks}
