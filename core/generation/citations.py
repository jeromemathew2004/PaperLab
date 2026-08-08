"""Turning ``[1]`` markers in generated text back into chunks.

Citations are numeric and positional: the prompt presents retrieved passages
numbered from 1, the model cites them inline as ``[1]``, and this module resolves
those markers against the exact list that was in the prompt. Numeric markers over
any generative alternative (asking for paper titles, or matching sentences to
chunks afterwards) because resolution is then *deterministic* -- a citation is
either a number that was in the prompt or it is not, with no fuzzy matching in
between. That is what makes Citation Faithfulness measurable later rather than
itself a judgement call.

**A marker naming a passage that was not in the prompt is dropped.** Small models
invent references, and the alternative to dropping is pointing a reader at an
arbitrary chunk -- a citation that looks authoritative and is wrong, which is
worse than no citation at all. Dropping keeps the failure visible instead: the
answer text still shows ``[7]``, and no reference appears for it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from core.generation.answer import Citation
from core.retrieval.vector_store.base import SearchResult

__all__ = ["CITATION_PATTERN", "extract_citations", "render_context"]

CITATION_PATTERN = re.compile(r"[\[［【](\d{1,3})[\]］】]")
"""Matches a single bracketed number, e.g. ``[2]``, ``［2］`` or ``【2】``.

Bounded to three digits so a stray ``[2024]`` in a sentence about a publication
year is not read as a citation of passage 2024. Consecutive citations
(``[1][2]``) match separately, which is the form the prompt asks for.

**Full-width and lenticular brackets are matched too, observed live rather
than anticipated.** ``prompts/qa.yaml`` asks for ASCII ``[``/``]``, but a real
run against a heavy-tier model answered with ``【5】`` -- CJK-style lenticular
brackets, a documented quirk of models with heavy multilingual pretraining --
and the answer's own citation was silently dropped: ``extract_citations``
found nothing, even though the model plainly intended to cite passage 5. This
keeps resolution deterministic (a fixed, known set of glyphs, not fuzzy
matching) while not depending on every backend obeying the prompt exactly.
"""


def render_context(results: Sequence[SearchResult]) -> str:
    """Number the retrieved passages for the prompt.

    Each passage is labelled with the page and section it came from, so the model
    can weigh a methods passage differently from a conclusion, and so a reader
    checking a citation has somewhere to look.

    Args:
        results: The passages going into the prompt, in prompt order. Position
            determines the citation number, so this must be the same sequence
            :func:`extract_citations` is later given.

    Returns:
        The numbered passages as one block. Empty when there are no results --
        the caller decides whether that is worth a model call at all.
    """
    return "\n\n".join(
        f"[{position}] (page {result.chunk.page_number}, {result.chunk.section.value})\n"
        f"{result.chunk.text}"
        for position, result in enumerate(results, start=1)
    )


def extract_citations(text: str, results: Sequence[SearchResult]) -> tuple[Citation, ...]:
    """Resolve the citation markers in ``text`` against the passages it saw.

    Args:
        text: The generated answer.
        results: The passages that were in the prompt, in prompt order -- the
            same sequence :func:`render_context` was given.

    Returns:
        One :class:`~core.generation.answer.Citation` per *distinct* marker that
        names a real passage, ordered by first appearance in ``text`` so a
        rendered reference list reads in the order the reader meets it. Markers
        outside the range are dropped; see the module docstring.
    """
    citations: list[Citation] = []
    seen: set[int] = set()
    for match in CITATION_PATTERN.finditer(text):
        marker = int(match.group(1))
        if marker in seen or not 1 <= marker <= len(results):
            continue
        seen.add(marker)
        citations.append(Citation(marker=marker, chunk=results[marker - 1].chunk))
    return tuple(citations)
