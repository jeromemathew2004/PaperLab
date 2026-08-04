"""Document ingestion, validation, metadata extraction, and section parsing."""

from core.parser.document import (
    Document,
    Page,
    PaperMetadata,
    Section,
    SectionKind,
    TextBlock,
)
from core.parser.exceptions import (
    CorruptedPDFError,
    EncryptedPDFError,
    FileTooLargeError,
    NoExtractableTextError,
    ParserError,
    TooManyPagesError,
    UnsupportedFileTypeError,
)
from core.parser.loader import DocumentLoader, PdfLoader, compute_checksum
from core.parser.metadata import extract_metadata
from core.parser.sections import classify_heading, parse_sections

__all__ = [
    "CorruptedPDFError",
    "Document",
    "DocumentLoader",
    "EncryptedPDFError",
    "FileTooLargeError",
    "NoExtractableTextError",
    "Page",
    "PaperMetadata",
    "ParserError",
    "PdfLoader",
    "Section",
    "SectionKind",
    "TextBlock",
    "TooManyPagesError",
    "UnsupportedFileTypeError",
    "classify_heading",
    "compute_checksum",
    "extract_metadata",
    "parse_sections",
]
