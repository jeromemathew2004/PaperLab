"""Recursive character chunking -- the sole tuned strategy for v1.

The idea is to break text at the most semantically meaningful boundary that
still yields pieces small enough to work with: try paragraphs first, then lines,
then sentences, then words, and only fall back to cutting mid-word when a single
word somehow exceeds the chunk size. A chunk therefore ends at a paragraph break
whenever one is available, and mid-sentence only as a last resort.

This is the same principle as LangChain's ``RecursiveCharacterTextSplitter``,
implemented directly here for two reasons: LangChain's use in this project is
scoped to the Chroma adapter (``docs/adr/0003-langchain-scope.md``), and the
splitter returns strings, which would lose the character offsets that
:mod:`core.chunking.chunker` needs to attribute a chunk to a page.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from core.chunking.chunker import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_MIN_CHUNK_CHARS,
    DEFAULT_SKIP_SECTIONS,
    Span,
    SpanChunker,
)
from core.parser.document import SectionKind
from core.registry import register

__all__ = ["DEFAULT_SEPARATORS", "RecursiveChunker"]

DEFAULT_SEPARATORS: tuple[str, ...] = ("\n\n", "\n", ". ", "; ", ", ", " ")
"""Break points from most to least preferred.

Section parsing joins a page's lines with ``"\\n"`` and drops blank lines, so
``"\\n"`` -- not ``"\\n\\n"`` -- is the workhorse for PDF-derived text; the
paragraph separator is kept for text that arrives with real blank lines. The
sentence separator is ``". "`` with the space required, so that "Fig. 3" and
"et al. 2017" are not treated as sentence ends.
"""


@register("chunking", "recursive")
class RecursiveChunker(SpanChunker):
    """Splits at the most meaningful separator that fits the size budget.

    Args:
        chunk_size: Maximum characters per chunk.
        chunk_overlap: Characters repeated between consecutive chunks.
        min_chunk_chars: Trailing chunks shorter than this merge into the
            previous chunk.
        skip_sections: Section kinds excluded from the output.
        separators: Break points in descending order of preference. An empty
            sequence degenerates to fixed-width splitting.

    Raises:
        ValueError: If a separator is the empty string. The empty string would
            match at every position; character-level splitting is already the
            built-in fallback and needs no separator entry.
    """

    def __init__(
        self,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        min_chunk_chars: int = DEFAULT_MIN_CHUNK_CHARS,
        skip_sections: Iterable[SectionKind] = DEFAULT_SKIP_SECTIONS,
        separators: Sequence[str] = DEFAULT_SEPARATORS,
    ) -> None:
        super().__init__(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            min_chunk_chars=min_chunk_chars,
            skip_sections=skip_sections,
        )
        if any(not separator for separator in separators):
            raise ValueError("Separators must be non-empty strings.")
        self.separators = tuple(separators)

    def split(self, text: str) -> list[Span]:
        """Break ``text`` at the best available separators, then pack to size."""
        return self.pack(self._atomize(text, 0, len(text), self.separators))

    def _atomize(self, text: str, start: int, end: int, separators: Sequence[str]) -> list[Span]:
        """Split ``text[start:end]``, descending through ``separators`` as needed.

        Returns the smallest pieces this strategy is willing to keep intact:
        each is no longer than :attr:`chunk_size`, and each ends at the most
        preferred separator that was able to divide its parent.
        """
        if not text[start:end].strip():
            return []
        if end - start <= self.chunk_size:
            return [(start, end)]
        for position, separator in enumerate(separators):
            pieces = _split_on(text, start, end, separator)
            if len(pieces) > 1:
                remaining = separators[position + 1 :]
                return [
                    span
                    for piece in pieces
                    for span in self._atomize(text, piece[0], piece[1], remaining)
                ]
        return _fixed_windows(start, end, self.chunk_size)


def _split_on(text: str, start: int, end: int, separator: str) -> list[Span]:
    """Return the spans between occurrences of ``separator``, *including* it.

    The separator stays attached to the piece it terminates, so a piece broken at
    ``". "`` keeps its full stop. Dropping it would silently rewrite the source
    text, and chunk text has to be verbatim for citation and faithfulness
    checking to mean anything. Trailing whitespace is trimmed off the chunk
    later, once packing has decided where the chunk actually ends.
    """
    spans: list[Span] = []
    cursor = start
    while cursor < end:
        hit = text.find(separator, cursor, end)
        if hit == -1:
            break
        stop = hit + len(separator)
        spans.append((cursor, stop))
        cursor = stop
    if cursor < end:
        spans.append((cursor, end))
    return spans


def _fixed_windows(start: int, end: int, size: int) -> list[Span]:
    """Cut ``[start, end)`` into consecutive windows of at most ``size``."""
    return [(cursor, min(cursor + size, end)) for cursor in range(start, end, size)]
