"""Fixed-size chunking -- the trivial fallback and the baseline to beat.

It cuts every ``chunk_size`` characters with no regard for word, sentence, or
paragraph boundaries, sliding the window forward by ``chunk_size -
chunk_overlap`` each time. That is a deliberately naive strategy and it is kept
for exactly that reason: chunking-strategy comparison is part of the evaluation
harness, and "recursive beats fixed" is only a claim worth making if fixed is
actually runnable through the same pipeline.
"""

from __future__ import annotations

from core.chunking.chunker import Span, SpanChunker
from core.registry import register

__all__ = ["FixedChunker"]


@register("chunking", "fixed")
class FixedChunker(SpanChunker):
    """Cuts text into overlapping fixed-width character windows.

    Takes the same constructor arguments as
    :class:`~core.chunking.chunker.SpanChunker`; section boundaries, overlap, and
    page attribution behave identically. Only the choice of break point differs.
    """

    def split(self, text: str) -> list[Span]:
        """Return windows of ``chunk_size`` characters, stepping by the overlap.

        Trailing whitespace is excluded so the final window is not padding.
        """
        end = len(text.rstrip())
        if end == 0:
            return []
        step = self.chunk_size - self.chunk_overlap  # positive: enforced in __init__
        spans: list[Span] = []
        cursor = 0
        while True:
            stop = min(cursor + self.chunk_size, end)
            spans.append((cursor, stop))
            if stop >= end:
                return spans
            cursor += step
