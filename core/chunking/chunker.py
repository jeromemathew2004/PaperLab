"""The chunking interface and the machinery every character-based chunker shares.

:class:`Chunker` is the seam configuration resolves through (``chunking:
recursive``). :class:`SpanChunker` sits underneath it and implements the parts
that are identical for every character-based strategy:

* walking a document's sections in reading order,
* mapping a chunk back to the exact page it starts on,
* merging small pieces into size-bounded chunks with overlap.

A concrete strategy therefore only has to answer one question -- *where does one
section's text divide?* -- by implementing :meth:`SpanChunker.split`. That is the
only thing recursive and fixed chunking actually disagree about, and it is the
only thing a future semantic chunker would need to override.

Chunkers work in character offsets rather than on substrings so that a chunk's
text is always a verbatim slice of the section it came from -- separators
included, nothing re-joined or normalized. Verbatim text is a correctness
requirement, not tidiness: a citation claims a chunk appears on a page of a PDF,
and faithfulness scoring compares generated claims against exactly these strings.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from bisect import bisect_right
from collections.abc import Iterable, Sequence

from core.chunking.chunk import Chunk, make_chunk_id
from core.parser.document import Document, Section, SectionKind

__all__ = [
    "DEFAULT_CHUNK_OVERLAP",
    "DEFAULT_CHUNK_SIZE",
    "DEFAULT_MIN_CHUNK_CHARS",
    "DEFAULT_SKIP_SECTIONS",
    "Chunker",
    "Span",
    "SpanChunker",
]

Span = tuple[int, int]
"""A half-open ``(start, end)`` character range within a section's text."""

PageMap = tuple[list[int], list[int]]
"""Parallel lists of ``(block start offset, page number)``, ascending by offset."""

DEFAULT_CHUNK_SIZE = 1000
"""Target chunk size in characters. ~1000 characters is roughly 250 tokens,
comfortably inside the 512-token window of both MVP embedding models
(``bge-small-en-v1.5``, ``e5-base-v2``) with room for their instruction
prefixes, while still being a large enough passage to answer a question from."""

DEFAULT_CHUNK_OVERLAP = 150
"""Characters of trailing context repeated at the start of the next chunk, so a
claim that straddles a chunk boundary survives intact in one of the two."""

DEFAULT_MIN_CHUNK_CHARS = 80
"""A trailing chunk shorter than this is folded back into its predecessor rather
than indexed on its own: a 20-character fragment retrieves noisily and cites
nothing useful. This only ever *merges* text, never discards it."""

DEFAULT_SKIP_SECTIONS: frozenset[SectionKind] = frozenset({SectionKind.REFERENCES})
"""Sections excluded from chunking by default. A bibliography is a list of other
papers' titles: it matches queries on surface keywords while answering none of
them, so indexing it costs recall precision for no gain. Callers that do want it
(a future citation-graph feature) can pass ``skip_sections=frozenset()``."""


class Chunker(ABC):
    """Splits a parsed :class:`Document` into retrievable :class:`Chunk` objects."""

    @abstractmethod
    def chunk(self, document: Document) -> tuple[Chunk, ...]:
        """Split ``document`` into chunks, in reading order.

        Args:
            document: A parsed, validated document.

        Returns:
            Chunks with contiguous ``index`` values starting at 0. A document
            with no usable text yields an empty tuple rather than raising --
            emptiness is a data condition the ingestion pipeline reports, not an
            error the chunker can resolve.
        """


class SpanChunker(Chunker, ABC):
    """Base for chunkers that choose split points within each section's text.

    Args:
        chunk_size: Maximum characters per chunk. Chunks may fall short of this
            at a section boundary, since sections are never merged together --
            a chunk spanning "end of Methodology, start of Results" would cite
            two sections at once.
        chunk_overlap: Characters of the previous chunk repeated at the start of
            the next. Must be smaller than ``chunk_size``.
        min_chunk_chars: Trailing chunks shorter than this are merged into the
            previous chunk of the same section.
        skip_sections: Section kinds excluded from the output entirely.

    Raises:
        ValueError: If the sizes are non-positive or the overlap is not smaller
            than the chunk size (which would prevent forward progress).
    """

    def __init__(
        self,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        min_chunk_chars: int = DEFAULT_MIN_CHUNK_CHARS,
        skip_sections: Iterable[SectionKind] = DEFAULT_SKIP_SECTIONS,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError(f"chunk_size must be positive; got {chunk_size}.")
        if chunk_overlap < 0:
            raise ValueError(f"chunk_overlap must not be negative; got {chunk_overlap}.")
        if chunk_overlap >= chunk_size:
            raise ValueError(
                f"chunk_overlap ({chunk_overlap}) must be smaller than chunk_size "
                f"({chunk_size}); otherwise chunking cannot advance through the text."
            )
        if min_chunk_chars < 0:
            raise ValueError(f"min_chunk_chars must not be negative; got {min_chunk_chars}.")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.min_chunk_chars = min_chunk_chars
        self.skip_sections = frozenset(skip_sections)

    @abstractmethod
    def split(self, text: str) -> list[Span]:
        """Return the chunk spans for one section's text.

        Implementations decide where the text divides and how much consecutive
        chunks overlap; :meth:`pack` is available to do the size-bounded packing
        once a strategy has chosen its candidate break points.

        Args:
            text: A single section's full text.

        Returns:
            Spans in ascending order of start offset, each within
            ``[0, len(text))``. Empty when there is nothing to index.
        """

    def chunk(self, document: Document) -> tuple[Chunk, ...]:
        """Split ``document`` section by section. See :meth:`Chunker.chunk`."""
        chunks: list[Chunk] = []
        for section in document.sections:
            if section.kind in self.skip_sections:
                continue
            # Section.text recomputes the join on every access, and the page map
            # is derived from it; both are built once per section, not per chunk.
            text = section.text
            spans = self._section_spans(text)
            if not spans:
                continue
            page_map = _build_page_map(section)
            for span in spans:
                start, end = _trim(text, span)
                if start >= end:
                    continue
                index = len(chunks)
                chunks.append(
                    Chunk(
                        id=make_chunk_id(document.checksum, index),
                        document_checksum=document.checksum,
                        index=index,
                        text=text[start:end],
                        page_number=_page_at(page_map, start),
                        section=section.kind,
                        section_title=section.title,
                    )
                )
        return tuple(chunks)

    def _section_spans(self, text: str) -> list[Span]:
        """Chunk spans for one section, with any runt tail folded back in."""
        if not text.strip():
            return []
        return self._absorb_short_tail(text, self.split(text))

    def pack(self, atoms: Sequence[Span]) -> list[Span]:
        """Greedily pack unbreakable pieces into chunks of at most ``chunk_size``.

        A chunk runs from its first atom's start to its last atom's end, so any
        separators between those atoms are preserved in the slice. Consecutive
        chunks share up to ``chunk_overlap`` characters of trailing context.

        Args:
            atoms: Non-overlapping spans in ascending order, each no longer than
                ``chunk_size`` -- the smallest pieces the strategy is willing to
                keep intact.

        Returns:
            Chunk spans in ascending order.
        """
        chunks: list[Span] = []
        current: list[Span] = []
        for atom in atoms:
            if current and atom[1] - current[0][0] > self.chunk_size:
                chunks.append((current[0][0], current[-1][1]))
                current = self._overlap_tail(current)
            current.append(atom)
        if current:
            chunks.append((current[0][0], current[-1][1]))
        return chunks

    def _overlap_tail(self, spans: list[Span]) -> list[Span]:
        """Return the atoms to repeat at the start of the next chunk.

        The first atom is never repeated: keeping it would let the next chunk
        start where the previous one did, and the merge loop would not advance.
        """
        if self.chunk_overlap <= 0 or len(spans) < 2:
            return []
        end = spans[-1][1]
        kept: list[Span] = []
        for span in reversed(spans[1:]):
            if end - span[0] > self.chunk_overlap:
                break
            kept.insert(0, span)
        return kept

    def _absorb_short_tail(self, text: str, spans: list[Span]) -> list[Span]:
        """Fold a runt final chunk into its predecessor.

        Long sections divide unevenly, and the remainder is often a line or two.
        Merging rather than dropping means the chunk exceeds ``chunk_size`` by at
        most ``min_chunk_chars`` and no text is lost.
        """
        if len(spans) < 2:
            return spans
        start, end = spans[-1]
        if len(text[start:end].strip()) >= self.min_chunk_chars:
            return spans
        merged = spans[:-1]
        merged[-1] = (merged[-1][0], end)
        return merged


def _trim(text: str, span: Span) -> Span:
    """Shrink ``span`` past leading and trailing whitespace.

    Strategies break on separators that are often whitespace, which would
    otherwise leave a chunk starting with a newline. Trimming the *span* rather
    than the sliced string keeps the offset used for page attribution pointing at
    the chunk's first real character.
    """
    start, end = span
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _build_page_map(section: Section) -> PageMap:
    """Index where each of a section's blocks begins within its joined text.

    :attr:`Section.text` joins blocks with a newline, so block boundaries land at
    computable offsets -- which is what lets a chunk report the page its first
    character was printed on even when the section spans a page break.
    """
    starts: list[int] = []
    pages: list[int] = []
    cursor = 0
    for block in section.blocks:
        starts.append(cursor)
        pages.append(block.page_number)
        cursor += len(block.text) + 1  # +1 for the "\n" Section.text joins on
    return starts, pages


def _page_at(page_map: PageMap, offset: int) -> int:
    """Return the page number of the block containing ``offset``."""
    starts, pages = page_map
    if not pages:
        raise ValueError("Cannot resolve a page for a section with no text blocks.")
    position = bisect_right(starts, offset) - 1
    return pages[max(position, 0)]
