"""The unit of retrieval: a chunk of a parsed paper, with its provenance.

A :class:`Chunk` is what gets embedded, stored, retrieved, reranked, and cited.
Everything a citation must be able to say -- which paper, which section, which
page -- travels with the chunk itself rather than being looked up later, because
by the time an answer is generated the ``Document`` is long out of scope.

Chunks are identified by ``id``, derived deterministically from the document
checksum and the chunk's position. Re-chunking the same paper with the same
settings therefore produces the same ids, which is what makes re-ingestion an
upsert instead of a duplicate insert.

The database's ``paper_id`` (``system_design_document.md`` §8) is assigned by
Postgres at persistence time and is deliberately absent here: the chunking stage
runs standalone in scripts and experiments where no database exists.
``document_checksum`` is the stable link back to the source paper.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.parser.document import SectionKind

__all__ = ["Chunk", "make_chunk_id"]

_ID_CHECKSUM_CHARS = 16
"""Prefix of the document checksum used in a chunk id. 16 hex characters (64
bits) keeps ids readable in logs while leaving collision probability across a
corpus of this size far below any other failure mode."""


def make_chunk_id(document_checksum: str, index: int) -> str:
    """Return the deterministic id for the ``index``-th chunk of a document.

    Args:
        document_checksum: SHA-256 hex digest of the source file.
        index: 0-based position of the chunk within the document.

    Returns:
        An id of the form ``"<checksum-prefix>-0007"``.

    Raises:
        ValueError: If ``index`` is negative or the checksum is too short to
            derive a stable prefix from.
    """
    if index < 0:
        raise ValueError(f"Chunk index must not be negative; got {index}.")
    if len(document_checksum) < _ID_CHECKSUM_CHARS:
        raise ValueError(
            f"Document checksum {document_checksum!r} is too short; expected at least "
            f"{_ID_CHECKSUM_CHARS} characters."
        )
    return f"{document_checksum[:_ID_CHECKSUM_CHARS]}-{index:04d}"


@dataclass(frozen=True, slots=True)
class Chunk:
    """A retrievable span of a paper, tagged with where it came from."""

    id: str
    document_checksum: str
    """SHA-256 of the source file; links the chunk to its ``Paper`` row."""

    index: int
    """0-based position within the document, in reading order."""

    text: str
    page_number: int
    """1-indexed page the chunk *starts* on. A chunk may run over a page break;
    the start page is what a citation points a reader at."""

    section: SectionKind
    section_title: str
    """The source heading (e.g. "3 Model Architecture"), preserved for display."""

    def __post_init__(self) -> None:
        if self.index < 0:
            raise ValueError(f"Chunk index must not be negative; got {self.index}.")
        if self.page_number < 1:
            raise ValueError(f"Page numbers are 1-indexed; got {self.page_number}.")

    @property
    def char_count(self) -> int:
        return len(self.text)
