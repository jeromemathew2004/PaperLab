"""The parsed-document representation that flows through the RAG pipeline.

A :class:`Document` is produced by :mod:`core.parser.loader` and consumed by the
chunking stage. It deliberately carries two views of the same paper:

* ``pages`` -- the raw per-page text, used for validation and for metadata
  heuristics that depend on physical layout (title block, arXiv stamp).
* ``sections`` -- the logical structure (Abstract, Introduction, ...), where each
  section holds :class:`TextBlock` pieces tagged with the page they came from.

The second view is what lets a chunk record both ``section`` and ``page_number``
exactly, as the ``Chunk`` table in ``system_design_document.md`` §8 requires,
rather than approximating a page for a section that spans several.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

__all__ = ["Document", "PaperMetadata", "Page", "Section", "SectionKind", "TextBlock"]


class SectionKind(StrEnum):
    """Canonical section categories.

    Papers name their sections inconsistently ("Methods", "Methodology",
    "Approach", "3 Model Architecture"); parsing normalizes to these so that
    retrieval filters and citation displays have a stable vocabulary. Headings
    that do not map to a known category keep their original text as the section
    ``title`` and are classified as :attr:`OTHER`.
    """

    FRONT_MATTER = "front_matter"
    ABSTRACT = "abstract"
    INTRODUCTION = "introduction"
    RELATED_WORK = "related_work"
    METHODOLOGY = "methodology"
    RESULTS = "results"
    DISCUSSION = "discussion"
    CONCLUSION = "conclusion"
    REFERENCES = "references"
    APPENDIX = "appendix"
    ACKNOWLEDGEMENTS = "acknowledgements"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Page:
    """One physical page of extracted text."""

    number: int
    """1-indexed page number, matching what a reader sees in a PDF viewer."""

    text: str

    def __post_init__(self) -> None:
        if self.number < 1:
            raise ValueError(f"Page numbers are 1-indexed; got {self.number}.")


@dataclass(frozen=True, slots=True)
class TextBlock:
    """A run of section text that originated on a single page."""

    page_number: int
    text: str


@dataclass(frozen=True, slots=True)
class Section:
    """A logical section of the paper."""

    kind: SectionKind
    title: str
    """The heading as it appeared in the source (e.g. "3 Model Architecture"),
    preserved for display; use :attr:`kind` for programmatic decisions."""

    blocks: tuple[TextBlock, ...] = ()

    @property
    def text(self) -> str:
        """The section's full text, blocks joined in reading order."""
        return "\n".join(block.text for block in self.blocks)

    @property
    def start_page(self) -> int | None:
        """Page the section begins on, or ``None`` if it has no blocks."""
        return self.blocks[0].page_number if self.blocks else None

    @property
    def end_page(self) -> int | None:
        """Page the section ends on, or ``None`` if it has no blocks."""
        return self.blocks[-1].page_number if self.blocks else None


@dataclass(frozen=True, slots=True)
class PaperMetadata:
    """Bibliographic metadata, best-effort.

    Every field is optional: PDF metadata is frequently absent, wrong, or filled
    in by the authoring tool ("Microsoft Word - final_v3.doc"). Extraction falls
    back to text heuristics and leaves a field ``None`` rather than guessing
    badly, so downstream code must treat these as untrusted hints.
    """

    title: str | None = None
    authors: tuple[str, ...] = ()
    abstract: str | None = None
    keywords: tuple[str, ...] = ()
    year: int | None = None
    doi: str | None = None
    venue: str | None = None
    """Where the work was published, as the paper's own front matter states it --
    "Proceedings of NAACL-HLT 2019". Kept verbatim rather than normalised to a
    canonical short name: no mapping from printed venue lines to canonical names
    exists in the project, and inventing one would turn a quotable fact into a
    guess. :mod:`core.evaluation.metadata` measures how close this gets."""


@dataclass(frozen=True, slots=True)
class Document:
    """A validated, parsed source document ready for chunking."""

    checksum: str
    """SHA-256 of the raw file bytes, used for upload deduplication."""

    source_path: Path
    pages: tuple[Page, ...]
    sections: tuple[Section, ...] = ()
    metadata: PaperMetadata = field(default_factory=PaperMetadata)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def full_text(self) -> str:
        """All page text joined in reading order."""
        return "\n".join(page.text for page in self.pages)

    def section(self, kind: SectionKind) -> Section | None:
        """Return the first section of ``kind``, or ``None`` if absent."""
        return next((s for s in self.sections if s.kind is kind), None)
