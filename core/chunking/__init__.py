"""Chunking strategies for splitting parsed documents into retrievable chunks.

Importing this package registers every bundled strategy under
:mod:`core.registry`, so ``registry.get("chunking", "recursive")`` resolves
without the caller importing the implementation module directly.
"""

from core.chunking.chunk import Chunk, make_chunk_id
from core.chunking.chunker import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_MIN_CHUNK_CHARS,
    DEFAULT_SKIP_SECTIONS,
    Chunker,
    Span,
    SpanChunker,
)
from core.chunking.fixed import FixedChunker
from core.chunking.recursive import DEFAULT_SEPARATORS, RecursiveChunker

__all__ = [
    "DEFAULT_CHUNK_OVERLAP",
    "DEFAULT_CHUNK_SIZE",
    "DEFAULT_MIN_CHUNK_CHARS",
    "DEFAULT_SEPARATORS",
    "DEFAULT_SKIP_SECTIONS",
    "Chunk",
    "Chunker",
    "FixedChunker",
    "RecursiveChunker",
    "Span",
    "SpanChunker",
    "make_chunk_id",
]
