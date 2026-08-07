"""Best-effort extraction of bibliographic metadata from a PDF.

Two sources are combined, in this order of trust:

1. The PDF information dictionary (``/Title``, ``/Author``, ...). Cheap and exact
   when present, but frequently empty or filled in by the authoring tool with
   junk like ``Microsoft Word - draft_v3.doc``.
2. Text heuristics over the first pages, which is how a human reads a paper's
   title block.

Anything that cannot be established confidently is left ``None``/empty. A wrong
title is worse than a missing one here, because it becomes the paper's display
name and part of the citation string.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from core.parser.document import Page, PaperMetadata, Section, SectionKind

__all__ = ["extract_metadata"]

_MAX_TITLE_CHARS = 250
_MIN_TITLE_CHARS = 6
_TITLE_SCAN_LINES = 4

# Producer-generated titles that are filenames rather than paper titles.
_JUNK_TITLE = re.compile(
    r"^(microsoft word\s*-|untitled|document\d*$|paper\d*$)|\.(docx?|pdf|tex|rtf|pages)$",
    re.IGNORECASE,
)

_DOI = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_KEYWORDS_LINE = re.compile(r"^\s*(?:key\s*words?|index terms)\s*[:\-—]\s*(?P<body>.+)$", re.I)
# Papers print "Keywords: ..." immediately under the abstract with no heading of
# its own, so it lands inside the parsed Abstract section and must be trimmed.
_KEYWORDS_MARKER = re.compile(r"\b(?:key\s*words?|index terms)\b\s*[:\-—]", re.IGNORECASE)
_ABSTRACT_BLOCK = re.compile(
    r"\babstract\b\s*[:\-—]?\s*(?P<body>.+?)"
    r"(?=\n\s*(?:keywords?|index terms|1[.)]?\s+introduction|introduction)\b|\Z)",
    re.IGNORECASE | re.DOTALL,
)

# Splits "A. Vaswani, N. Shazeer and L. Jones" into names.
_AUTHOR_SPLIT = re.compile(r"\s*(?:;|,|\band\b|&)\s*", re.IGNORECASE)
# A line that looks like affiliations/emails rather than a title continuation.
_NON_TITLE_LINE = re.compile(
    r"@|\b(?:university|institute|laborator|department|inc\.|corp\.|llc|google|microsoft|arxiv|"
    r"preprint|copyright|proceedings|conference|doi:)\b",
    re.IGNORECASE,
)
_NAME_PUNCTUATION = frozenset("'`-.")


def _is_name_token(token: str) -> bool:
    """Whether a token could be part of a person's name.

    A function rather than a regular expression because ``[A-Z]`` is ASCII-only,
    and the author it silently dropped was Łukasz Kaiser. ``str.isupper`` knows
    about the rest of the alphabet.
    """
    if not token or not token[0].isupper():
        return False
    return all(character.isalpha() or character in _NAME_PUNCTUATION for character in token)


# Front-matter that is printed *above* the title: publisher permission notices,
# proceedings headers, copyright lines, arXiv stamps. Skipped rather than treated
# as the end of the title -- see _title_from_text.
_PREAMBLE_LINE = re.compile(
    r"\b(?:proceedings of|conference on|workshop on|symposium|journal of|"
    r"transactions on|copyright|all rights reserved|association for|"
    r"grants permission|provided proper attribution|licensed under|"
    r"creative commons|arxiv:|preprint|to appear in|accepted (?:at|to)|"
    r"submitted to|published in)\b|©|c⃝",
    re.IGNORECASE,
)
_PAGE_NUMBER_LINE = re.compile(r"^\d{1,5}$")
_FOOTNOTE_MARKER = re.compile(r"[*∗†‡§¶]|\d+$")

# Lines that state where the work was published, as opposed to merely containing
# a year. Ordered preference over an arXiv stamp: see _year.
_VENUE_LINE = re.compile(
    r"\b(?:proceedings of|conference on|workshop on|symposium|journal of|"
    r"transactions on|copyright|association for|in press|to appear in|"
    r"accepted (?:at|to)|published in)\b|©|c⃝",
    re.IGNORECASE,
)
_ARXIV_LINE = re.compile(r"\barxiv:", re.IGNORECASE)
_PAGE_RANGE = re.compile(r"^(?:pages|pp\.?)\b", re.IGNORECASE)
_BODY_START = re.compile(r"^(?:abstract|introduction|\d+[.)]?\s+introduction)\b", re.IGNORECASE)

_MIN_VENUE_CHARS = 6
_AUTHOR_SCAN_WINDOW = 40
"""Lines of page one searched for an author block.

Wider than the title scan because papers that set one author per line interleave
each with an affiliation and an e-mail, so eight authors occupy twenty-four
lines before the abstract begins.
"""

_TITLE_SCAN_WINDOW = 20
"""Lines of page one inspected while looking for the title.

Wider than the title itself can be, because front matter is skipped rather than
stopped at, and a permission notice can run to three lines before the title.
"""


def _clean(value: object) -> str | None:
    """Normalize a PDF info-dictionary value to a non-empty stripped string."""
    if value is None:
        return None
    text = str(value).replace("\x00", "").strip()
    return text or None


def _normalize_info(info: Mapping[str, object] | None) -> dict[str, str]:
    """Lowercase info-dict keys and drop the leading ``/``.

    Accepts both raw pypdf keys (``/Title``) and already-normalized ones
    (``title``) so the caller is not coupled to one PDF backend.
    """
    if not info:
        return {}
    normalized: dict[str, str] = {}
    for key, value in info.items():
        cleaned = _clean(value)
        if cleaned is not None:
            normalized[str(key).lstrip("/").lower()] = cleaned
    return normalized


def _title_from_info(info: Mapping[str, str]) -> str | None:
    title = info.get("title")
    if not title or _JUNK_TITLE.search(title):
        return None
    collapsed = " ".join(title.split())
    if len(collapsed) < _MIN_TITLE_CHARS or len(collapsed) > _MAX_TITLE_CHARS:
        return None
    return collapsed


def _title_from_text(pages: Sequence[Page]) -> str | None:
    """Read the title off the top of page one.

    Takes the first substantive line and any immediate continuation lines, which
    is how multi-line titles are laid out, stopping at anything that looks like
    an author list, affiliation, or e-mail.

    **Front matter is skipped, not stopped at.** A line that cannot be a title is
    two different things depending on whether the title has started: before it,
    the line is a publisher banner or proceedings header printed *above* the
    title; after it, the line is the author block. Treating the first kind as the
    second is what made an untitled paper of one carrying a three-line permission
    notice — the scan broke on line one and collected nothing.
    """
    if not pages:
        return None
    lines = [line.strip() for line in pages[0].text.splitlines()]
    parts: list[str] = []
    for line in lines[:_TITLE_SCAN_WINDOW]:
        if not line:
            if parts:
                break
            continue
        if not parts:
            if _is_front_matter(line):
                continue
        elif (
            _NON_TITLE_LINE.search(line)
            or _looks_like_authors(line)
            or _looks_like_single_author(line)
        ):
            break
        parts.append(line)
        if len(parts) >= _TITLE_SCAN_LINES or len(" ".join(parts)) > _MAX_TITLE_CHARS:
            break
    if not parts:
        return None
    title = " ".join(" ".join(parts).split())
    if len(title) < _MIN_TITLE_CHARS:
        return None
    return title[:_MAX_TITLE_CHARS]


def _is_front_matter(line: str) -> bool:
    """Whether a line printed before the title is part of the front matter.

    Four shapes, all observed on real papers: a publisher or proceedings notice,
    a bare page number, an affiliation or e-mail, and the continuation of a
    sentence begun by one of those — which is why a lowercase opening counts. A
    title effectively never begins mid-sentence, and the permission notices that
    prompted this run to three lines of which only the first names a publisher.
    """
    return bool(
        _PREAMBLE_LINE.search(line)
        or _PAGE_NUMBER_LINE.match(line)
        or _NON_TITLE_LINE.search(line)
        or line[:1].islower()
    )


def _looks_like_single_author(line: str) -> bool:
    """Whether a line is one author's name carrying a footnote marker.

    Papers that set one author per line — ``Ashish Vaswani*`` — defeat
    :func:`_looks_like_authors`, which needs two names on a line to be sure. The
    marker is what makes a single name safe to recognise: it separates an author
    from a two-word title continuation such as ``Language Understanding``, which
    carries none.
    """
    if not _FOOTNOTE_MARKER.search(line):
        return False
    tokens = _FOOTNOTE_MARKER.sub("", line).split()
    return 1 < len(tokens) <= 4 and all(_is_name_token(token) for token in tokens)


def _looks_like_authors(line: str) -> bool:
    """Heuristic: a short line of capitalized name-shaped tokens."""
    if len(line) > 200 or _NON_TITLE_LINE.search(line):
        return False
    candidates = [part.strip() for part in _AUTHOR_SPLIT.split(line) if part.strip()]
    if len(candidates) < 2:
        return False
    named = 0
    for candidate in candidates:
        tokens = candidate.split()
        if 1 < len(tokens) <= 4 and all(_is_name_token(token) for token in tokens):
            named += 1
    return named >= 2


def _authors(info: Mapping[str, str], pages: Sequence[Page], title: str | None) -> tuple[str, ...]:
    """The author list, from the info dictionary or the page-one author block.

    Three sources in descending order of confidence. The info dictionary when it
    has one; then a single line carrying several names, which is unambiguous;
    then a *column* of one name per line, which is not, and is therefore read
    last and under the extra condition described in
    :func:`_authors_one_per_line`.
    """
    raw = info.get("author")
    if raw:
        parsed = tuple(part.strip() for part in _AUTHOR_SPLIT.split(raw) if part.strip())
        if parsed:
            return parsed
    if not pages:
        return ()
    for line in (line.strip() for line in pages[0].text.splitlines()):
        if not line or (title and line in title):
            continue
        if _looks_like_authors(line):
            return tuple(part.strip() for part in _AUTHOR_SPLIT.split(line) if part.strip())
    return _authors_one_per_line(pages[0], title)


def _authors_one_per_line(page: Page, title: str | None) -> tuple[str, ...]:
    """Read an author block laid out one name per line.

    Two names on a line is self-evidently an author list; one name is not --
    ``Google Brain`` and ``Language Understanding`` are both shaped exactly like
    a name. What disambiguates it is the *layout* these papers use: each author
    is followed by their affiliation and e-mail, so a name-shaped line
    immediately followed by an affiliation is an author, and a name-shaped line
    that is *itself* an affiliation is not.

    Scanning stops at the abstract, because everything below it is prose in which
    name-shaped lines mean something else entirely.
    """
    lines = [line.strip() for line in page.text.splitlines()]
    found: list[str] = []
    for index, line in enumerate(lines[:_AUTHOR_SCAN_WINDOW]):
        if not line:
            continue
        if _BODY_START.match(line):
            break
        if (title and line in title) or _NON_TITLE_LINE.search(line):
            continue
        if not _is_name_shaped(line) or not _followed_by_affiliation(lines, index):
            continue
        name = " ".join(_FOOTNOTE_MARKER.sub("", line).split())
        if name and name not in found:
            found.append(name)
    return tuple(found)


def _is_name_shaped(line: str) -> bool:
    """Whether a line is two to four capitalized, name-like tokens."""
    tokens = _FOOTNOTE_MARKER.sub("", line).split()
    return 1 < len(tokens) <= 4 and all(_is_name_token(token) for token in tokens)


def _followed_by_affiliation(lines: Sequence[str], index: int) -> bool:
    """Whether the next non-empty line is an affiliation or e-mail."""
    for following in lines[index + 1 : index + 4]:
        if not following:
            continue
        return bool(_NON_TITLE_LINE.search(following))
    return False


def _venue(pages: Sequence[Page]) -> str | None:
    """Where the paper says it was published, from its own front matter.

    The same lines :func:`_year` trusts for a date, kept as text: a conference
    footer or a proceedings header states the venue outright, and no other line
    on the page does.

    Trailing page ranges and locations are dropped by keeping comma-separated
    segments only up to the one carrying the year -- ``31st Conference on Neural
    Information Processing Systems (NIPS 2017), Long Beach, CA, USA.`` is a venue
    followed by an address, and ``Proceedings of NAACL-HLT 2019, pages
    4171-4186`` is a venue followed by pagination.
    """
    for raw in (line.strip() for line in (pages[0].text.splitlines() if pages else [])):
        if not raw or not _VENUE_LINE.search(raw):
            continue
        trimmed = _trim_venue(raw)
        if len(trimmed) >= _MIN_VENUE_CHARS:
            return trimmed
    return None


def _trim_venue(line: str) -> str:
    """Drop the address or pagination printed after a venue name."""
    kept: list[str] = []
    for segment in (part.strip() for part in line.split(",")):
        if _PAGE_RANGE.match(segment):
            break
        kept.append(segment)
        if _YEAR.search(segment):
            break
    return ", ".join(kept).rstrip(" .")


def _abstract(
    info: Mapping[str, str], pages: Sequence[Page], sections: Sequence[Section]
) -> str | None:
    for section in sections:
        if section.kind is SectionKind.ABSTRACT and section.text.strip():
            body = _KEYWORDS_MARKER.split(section.text, maxsplit=1)[0]
            if body.strip():
                return " ".join(body.split())

    head = "\n".join(page.text for page in pages[:2])
    match = _ABSTRACT_BLOCK.search(head)
    if match:
        body = " ".join(match.group("body").split())
        if len(body) >= 40:
            return body

    # Many publishers put the abstract in the PDF's /Subject field.
    subject = info.get("subject")
    if subject and len(subject) >= 40:
        return " ".join(subject.split())
    return None


def _keywords(info: Mapping[str, str], pages: Sequence[Page]) -> tuple[str, ...]:
    raw = info.get("keywords")
    if not raw:
        for line in "\n".join(page.text for page in pages[:2]).splitlines():
            match = _KEYWORDS_LINE.match(line)
            if match:
                raw = match.group("body")
                break
    if not raw:
        return ()
    parts = [part.strip(" .;") for part in re.split(r"[;,]", raw)]
    return tuple(part for part in parts if part)


def _year(info: Mapping[str, str], pages: Sequence[Page]) -> int | None:
    """The paper's publication year, from a line that actually claims to state one.

    **Only lines carrying a publication marker are read**, in preference order.
    Taking the first year anywhere on page one — which this did — reads whichever
    number is printed highest, and on a real paper that is a citation or a dataset
    name long before it is the publication: the Transformer paper was dated 2014
    because ``WMT 2014`` appears in its abstract, thirty lines above the ``NIPS
    2017`` in its footer.

    A venue or copyright line is trusted over an arXiv stamp because the stamp
    dates *that upload*, not the work: the same paper's current arXiv line reads
    ``2 Aug 2023`` for its seventh revision.

    Returns ``None`` rather than guessing, on the module's standing principle
    that a wrong value is worse than a missing one — a year is part of the
    citation string and of any benchmark record built from it.
    """
    upper_bound = datetime.now(UTC).year + 1
    lines = pages[0].text.splitlines() if pages else []
    for marker in (_VENUE_LINE, _ARXIV_LINE):
        for line in lines:
            if not marker.search(line):
                continue
            for candidate in _YEAR.findall(line):
                value = int(candidate)
                if 1900 <= value <= upper_bound:
                    return value
    # /CreationDate is the file's creation, not the paper's publication, so it is
    # only a fallback: "D:20240115120000+05'00'".
    created = info.get("creationdate") or info.get("moddate")
    if created:
        digits = re.sub(r"^D:", "", created)[:4]
        if digits.isdigit():
            value = int(digits)
            if 1900 <= value <= upper_bound:
                return value
    return None


def _doi(info: Mapping[str, str], pages: Sequence[Page]) -> str | None:
    haystacks = [info.get("doi", ""), info.get("subject", "")]
    haystacks.extend(page.text for page in pages[:3])
    for haystack in haystacks:
        match = _DOI.search(haystack)
        if match:
            return match.group(0).rstrip(".,;)")
    return None


def extract_metadata(
    info: Mapping[str, object] | None,
    pages: Sequence[Page],
    sections: Sequence[Section] = (),
) -> PaperMetadata:
    """Extract bibliographic metadata from a PDF's info dict and page text.

    Args:
        info: The PDF information dictionary, or ``None`` if absent. Keys may be
            raw (``/Title``) or normalized (``title``).
        pages: Pages in reading order; only the first few are inspected.
        sections: Parsed sections, if available. Supplying them yields a far more
            reliable abstract than the text fallback.

    Returns:
        A :class:`PaperMetadata` with unresolved fields left ``None``/empty.
    """
    normalized = _normalize_info(info)
    title = _title_from_info(normalized) or _title_from_text(pages)
    return PaperMetadata(
        title=title,
        authors=_authors(normalized, pages, title),
        abstract=_abstract(normalized, pages, sections),
        keywords=_keywords(normalized, pages),
        year=_year(normalized, pages),
        doi=_doi(normalized, pages),
        venue=_venue(pages),
    )
