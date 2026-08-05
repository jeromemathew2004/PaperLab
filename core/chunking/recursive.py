"""Recursive character chunking -- the sole tuned strategy for v1.

The idea is to break text at the most semantically meaningful boundary that
still yields pieces small enough to work with: try paragraphs first, then lines,
then sentences, then words, and only fall back to cutting mid-word when a single
word somehow exceeds the chunk size. A chunk therefore ends at a paragraph break
whenever one is available, and mid-sentence only as a last resort.

The split itself is delegated to LangChain's ``RecursiveCharacterTextSplitter``
(``langchain-text-splitters``) rather than reimplemented -- library-first over
custom logic is the default per ``docs/adr/0008-library-first-implementation.md``,
which supersedes the narrower LangChain scope in ADR-0003. What stays
project-specific is recovering each chunk's character offset via
``add_start_index``, since :mod:`core.chunking.chunker` needs offsets, not just
strings, to attribute a chunk to a page -- and verifying that offset always
recovers the chunk verbatim from the source text, which citation and
faithfulness checking depend on.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from langchain_text_splitters import RecursiveCharacterTextSplitter as _LangChainSplitter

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
        self._splitter = _LangChainSplitter(
            # "" is LangChain's signal to fall back to character-level splitting
            # once every real separator has been tried and a piece still exceeds
            # chunk_size -- the "cut mid-word as a last resort" rule.
            separators=[*self.separators, ""],
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            # "end": the separator stays attached to the piece it terminates
            # (LangChain's default instead attaches it to the *next* piece),
            # matching DEFAULT_SEPARATORS' contract that a chunk broken at ". "
            # keeps its full stop.
            keep_separator="end",
            add_start_index=True,
        )

    def split(self, text: str) -> list[Span]:
        """Break ``text`` at the best available separators, then pack to size."""
        spans: list[Span] = []
        for doc in self._splitter.create_documents([text]):
            start = doc.metadata["start_index"]
            spans.append((start, start + len(doc.page_content)))
        return spans
