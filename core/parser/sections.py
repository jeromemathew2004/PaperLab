"""Split a paper's page text into logical sections.

Section provenance is not cosmetic: a chunk's ``section`` is what lets a citation
say "Methodology, p. 4" instead of "somewhere in the PDF", and it is a retrieval
filter dimension. Detection is heuristic -- PDFs carry no structural markup, so
headings are recovered from line shape -- and deliberately conservative: a line
becomes a heading only on a strong signal, because a false positive fragments a
section while a false negative merely merges two.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from core.parser.document import Page, Section, SectionKind, TextBlock

__all__ = ["classify_heading", "parse_sections"]

# Substring probes applied to a normalized heading, in priority order. Order
# matters: "conclusions and future work" must hit CONCLUSION before a looser
# probe claims it.
_HEADING_PROBES: tuple[tuple[SectionKind, tuple[str, ...]], ...] = (
    (SectionKind.ABSTRACT, ("abstract", "summary")),
    (SectionKind.INTRODUCTION, ("introduction", "motivation", "overview")),
    (
        SectionKind.RELATED_WORK,
        ("related work", "prior work", "previous work", "background", "literature review"),
    ),
    (
        SectionKind.METHODOLOGY,
        (
            "methodology",
            "methods",
            "method",
            "approach",
            "model architecture",
            "architecture",
            "system design",
            "implementation",
            "experimental setup",
            "materials",
            "dataset",
            "data collection",
        ),
    ),
    (
        SectionKind.RESULTS,
        ("results", "findings", "experiments", "experiment", "evaluation", "ablation"),
    ),
    # CONCLUSION is probed before DISCUSSION so that "Conclusions and Future
    # Work" -- an extremely common heading -- is not claimed by "future work".
    (SectionKind.CONCLUSION, ("conclusions", "conclusion", "concluding remarks")),
    (
        SectionKind.DISCUSSION,
        ("discussion", "analysis", "limitations", "threats to validity", "future work"),
    ),
    (SectionKind.REFERENCES, ("references", "bibliography", "works cited")),
    (SectionKind.APPENDIX, ("appendix", "appendices", "supplementary")),
    (
        SectionKind.ACKNOWLEDGEMENTS,
        ("acknowledgements", "acknowledgments", "acknowledgement", "acknowledgment"),
    ),
)

# "3 Model Architecture", "3.1. Encoder", "IV. Results". The top-level number is
# capped at two digits so that a body line beginning with a year ("2017 saw ...")
# is not mistaken for a heading.
_NUMBERED_HEADING = re.compile(
    r"^(?P<number>(?:\d{1,2}|[IVXL]{1,5})(?:\.\d{1,2})*)[.)]?\s+(?P<title>\S.*)$"
)

# "Abstract", "RELATED WORK" -- accepted only when it classifies to a known kind.
_BARE_HEADING = re.compile(r"^(?P<title>[A-Za-z][A-Za-z0-9 \-&/',:]*)$")

_MAX_HEADING_CHARS = 80
_MAX_BARE_HEADING_WORDS = 6
_SENTENCE_ENDINGS = (".", ",", ";", ":", "?", "!")
_LEADING_NUMBER = re.compile(r"^(?:\d{1,2}|[IVXL]{1,5})(?:\.\d{1,2})*[.)]?\s+")


def _normalize(title: str) -> str:
    """Strip section numbering and punctuation, and lowercase."""
    return _LEADING_NUMBER.sub("", title.strip().lower()).strip(" .:-")


def classify_heading(title: str) -> SectionKind:
    """Map a heading's text to a canonical :class:`SectionKind`.

    Args:
        title: Heading text, with or without its leading section number.

    Returns:
        The matching kind, or :attr:`SectionKind.OTHER` when nothing matches.
    """
    normalized = _normalize(title)
    if not normalized:
        return SectionKind.OTHER
    for kind, probes in _HEADING_PROBES:
        if any(probe in normalized for probe in probes):
            return kind
    return SectionKind.OTHER


def _classify_bare_heading(title: str) -> SectionKind | None:
    """Classify an *unnumbered* line, which needs a far stricter test.

    A numbered line is already known to be a heading, so a loose substring probe
    is safe there. An unnumbered line has nothing but its own text to go on, and
    a body line such as "we then evaluate the results on three benchmarks"
    contains "results" while being ordinary prose. Requiring the heading phrase
    at the *start* of a short line rejects that without losing real headings like
    "Conclusions and Future Work".

    Returns:
        The matching kind, or ``None`` if the line is not a recognized heading.
    """
    normalized = _normalize(title)
    if not normalized or len(normalized.split()) > _MAX_BARE_HEADING_WORDS:
        return None
    for kind, probes in _HEADING_PROBES:
        for probe in probes:
            if normalized == probe or normalized.startswith(f"{probe} "):
                return kind
    return None


def _detect_heading(line: str) -> tuple[SectionKind, str] | None:
    """Decide whether ``line`` is a section heading.

    Returns:
        ``(kind, heading_text)`` if the line is a heading, else ``None``.
    """
    if not line or len(line) > _MAX_HEADING_CHARS:
        return None
    if line.endswith(_SENTENCE_ENDINGS) and not line.endswith(".."):
        # Headings are rarely punctuated as sentences; body lines usually are.
        return None

    numbered = _NUMBERED_HEADING.match(line)
    if numbered:
        title = numbered.group("title").strip()
        if title and title[0].isupper():
            # A numbered heading is a strong enough signal to accept even when it
            # does not match a known category (e.g. "4 Positional Encoding").
            return classify_heading(title), line

    bare = _BARE_HEADING.match(line)
    if bare and line[0].isupper():
        kind = _classify_bare_heading(bare.group("title"))
        if kind is not None:
            return kind, line

    return None


@dataclass
class _SectionBuilder:
    """Accumulates a section's lines, keyed by the page they appeared on."""

    kind: SectionKind
    title: str
    lines_by_page: dict[int, list[str]] = field(default_factory=dict)

    def add(self, page_number: int, line: str) -> None:
        self.lines_by_page.setdefault(page_number, []).append(line)

    def build(self) -> Section:
        blocks = tuple(
            TextBlock(page_number=page, text="\n".join(lines))
            for page, lines in self.lines_by_page.items()
        )
        return Section(kind=self.kind, title=self.title, blocks=blocks)


def parse_sections(pages: Sequence[Page]) -> tuple[Section, ...]:
    """Split pages into sections at detected headings.

    Text appearing before the first heading (title block, author list) becomes a
    :attr:`SectionKind.FRONT_MATTER` section. If no heading is detected anywhere,
    the whole document is returned as a single :attr:`SectionKind.OTHER` section
    so that downstream chunking always has something to work with.

    Args:
        pages: Pages in reading order.

    Returns:
        Sections in reading order; sections that captured no text are omitted.
    """
    builders: list[_SectionBuilder] = []
    current = _SectionBuilder(SectionKind.FRONT_MATTER, "Front Matter")
    found_heading = False

    for page in pages:
        for raw_line in page.text.splitlines():
            line = raw_line.strip()
            heading = _detect_heading(line)
            if heading is not None:
                builders.append(current)
                current = _SectionBuilder(kind=heading[0], title=heading[1])
                found_heading = True
            elif line:
                current.add(page.number, line)
    builders.append(current)

    if not found_heading:
        body = builders[0]
        body.kind = SectionKind.OTHER
        body.title = "Body"

    return tuple(builder.build() for builder in builders if builder.lines_by_page)
