"""Loading and validating source documents.

:class:`DocumentLoader` is the seam between "some file on disk" and the rest of
the pipeline. v1 ships one implementation, :class:`PdfLoader`, built directly on
``pypdf``.

Validation happens here rather than at the API boundary so that the engine is
safe to use standalone (scripts, experiments, tests), and it runs cheapest-check
first: a 2 GB upload is rejected on its ``stat()`` size without ever being read
into memory.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from io import BytesIO
from pathlib import Path

import pypdf
from pypdf.errors import PdfReadError

from core.parser.document import Document, Page
from core.parser.exceptions import (
    CorruptedPDFError,
    EncryptedPDFError,
    FileTooLargeError,
    NoExtractableTextError,
    TooManyPagesError,
    UnsupportedFileTypeError,
)
from core.parser.metadata import extract_metadata
from core.parser.sections import parse_sections

__all__ = ["DEFAULT_MAX_FILE_SIZE_MB", "DEFAULT_MAX_PAGES", "DocumentLoader", "PdfLoader"]

DEFAULT_MAX_FILE_SIZE_MB = 50.0
DEFAULT_MAX_PAGES = 200
DEFAULT_MIN_TEXT_CHARS = 200
"""Below this many extracted characters a PDF is treated as having no text layer.
Set from the observation that even a one-page paper carries several thousand
characters, while a scanned page yields a handful of stray ligatures at most."""

_PDF_MAGIC = b"%PDF"
_BYTES_PER_MB = 1024 * 1024


def compute_checksum(data: bytes) -> str:
    """Return the SHA-256 hex digest of ``data``, used for upload dedup."""
    return hashlib.sha256(data).hexdigest()


class DocumentLoader(ABC):
    """Turns a file on disk into a validated :class:`Document`."""

    @abstractmethod
    def load(self, path: Path) -> Document:
        """Load, validate, and parse the document at ``path``.

        Raises:
            ParserError: If the file is missing, the wrong type, too large, or
                otherwise unusable. Subclass determines the specific reason.
        """


class PdfLoader(DocumentLoader):
    """Loads research papers from PDF files.

    Args:
        max_file_size_mb: Reject files larger than this.
        max_pages: Reject documents with more pages than this.
        min_text_chars: Total extracted characters below which the PDF is treated
            as scanned/image-only and rejected.
    """

    def __init__(
        self,
        *,
        max_file_size_mb: float = DEFAULT_MAX_FILE_SIZE_MB,
        max_pages: int = DEFAULT_MAX_PAGES,
        min_text_chars: int = DEFAULT_MIN_TEXT_CHARS,
    ) -> None:
        if max_file_size_mb <= 0:
            raise ValueError("max_file_size_mb must be positive.")
        if max_pages <= 0:
            raise ValueError("max_pages must be positive.")
        if min_text_chars < 0:
            raise ValueError("min_text_chars must not be negative.")
        self.max_file_size_mb = max_file_size_mb
        self.max_pages = max_pages
        self.min_text_chars = min_text_chars

    def load(self, path: Path) -> Document:
        """Load, validate, and parse a PDF.

        Args:
            path: Path to the PDF file.

        Returns:
            A :class:`Document` with pages, sections, metadata, and checksum.

        Raises:
            UnsupportedFileTypeError: Path is missing, not a file, or not a PDF.
            FileTooLargeError: File exceeds ``max_file_size_mb``.
            CorruptedPDFError: Bytes are not a readable PDF.
            EncryptedPDFError: PDF is password-protected.
            TooManyPagesError: Document exceeds ``max_pages``.
            NoExtractableTextError: PDF has no usable text layer.
        """
        self._validate_path(path)
        data = path.read_bytes()
        checksum = compute_checksum(data)

        reader = self._open(data, path)
        page_count = len(reader.pages)
        if page_count > self.max_pages:
            raise TooManyPagesError(
                f"{path.name} has {page_count} pages, exceeding the {self.max_pages}-page limit."
            )
        if page_count == 0:
            raise CorruptedPDFError(f"{path.name} contains no pages.")

        pages = self._extract_pages(reader)
        total_chars = sum(len(page.text.strip()) for page in pages)
        if total_chars < self.min_text_chars:
            raise NoExtractableTextError(
                f"{path.name} yielded only {total_chars} characters of text and appears to be "
                "scanned or image-only. OCR is not supported; upload a text-based PDF."
            )

        sections = parse_sections(pages)
        metadata = extract_metadata(reader.metadata, pages, sections)
        return Document(
            checksum=checksum,
            source_path=path,
            pages=pages,
            sections=sections,
            metadata=metadata,
        )

    def _validate_path(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            raise UnsupportedFileTypeError(f"No such file: {path}")
        if path.suffix.lower() != ".pdf":
            raise UnsupportedFileTypeError(
                f"{path.name} is not a PDF; only PDF uploads are supported."
            )
        size_mb = path.stat().st_size / _BYTES_PER_MB
        if size_mb > self.max_file_size_mb:
            raise FileTooLargeError(
                f"{path.name} is {size_mb:.1f} MB, exceeding the "
                f"{self.max_file_size_mb:.0f} MB limit."
            )

    def _open(self, data: bytes, path: Path) -> pypdf.PdfReader:
        """Parse bytes into a reader, normalizing pypdf's failures into ours."""
        if not data.startswith(_PDF_MAGIC):
            raise CorruptedPDFError(f"{path.name} is not a valid PDF (missing PDF header).")
        try:
            reader = pypdf.PdfReader(BytesIO(data))
        except (PdfReadError, ValueError, OSError) as exc:
            raise CorruptedPDFError(f"{path.name} could not be read as a PDF: {exc}") from exc

        if reader.is_encrypted:
            # Many PDFs carry an owner password only; an empty user password
            # opens them, so try that before rejecting.
            try:
                opened = reader.decrypt("")
            except (PdfReadError, NotImplementedError) as exc:
                raise EncryptedPDFError(
                    f"{path.name} is encrypted and could not be opened: {exc}"
                ) from exc
            if not opened:
                raise EncryptedPDFError(
                    f"{path.name} is password-protected; upload an unprotected copy."
                )
        return reader

    def _extract_pages(self, reader: pypdf.PdfReader) -> tuple[Page, ...]:
        """Extract text per page.

        A page whose text cannot be extracted yields an empty string rather than
        failing the whole document -- one malformed page in a 20-page paper
        should not lose the other 19. A document that is broken throughout is
        still caught by the total-character check in :meth:`load`.

        **NUL bytes are removed here**, at the one edge PDF text enters through.
        Some encodings leave them in the text layer, and PostgreSQL rejects them
        in a text column outright -- two papers failed to index with
        ``psycopg.DataError`` after parsing and chunking perfectly well, which
        spends the whole embedding pass before failing. Stripping them at the
        source keeps every downstream consumer from needing to know.
        """
        pages: list[Page] = []
        for index, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception:  # noqa: BLE001 - pypdf raises assorted types per page
                text = ""
            pages.append(Page(number=index, text=text.replace("\x00", "")))
        return tuple(pages)
