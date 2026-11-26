"""Exceptions raised while loading and parsing source documents.

Every exception carries a stable ``code`` string. The API layer maps that code
into its error envelope, so rejection reasons stay consistent between the Python
engine and the HTTP surface without a separate translation table.
"""

from __future__ import annotations

from typing import ClassVar

__all__ = [
    "CorruptedPDFError",
    "EncryptedPDFError",
    "FileTooLargeError",
    "NoExtractableTextError",
    "ParserError",
    "TooManyPagesError",
    "UnsupportedFileTypeError",
]


class ParserError(Exception):
    """Base class for every document loading/parsing failure.

    Callers that only need "the upload was rejected" can catch this; callers that
    render a specific message to the user should catch the subclasses.
    """

    code: ClassVar[str] = "parser_error"


class UnsupportedFileTypeError(ParserError):
    """The file is not a format this loader handles (v1 accepts PDF only)."""

    code: ClassVar[str] = "unsupported_file_type"


class FileTooLargeError(ParserError):
    """The file exceeds the configured maximum upload size."""

    code: ClassVar[str] = "file_too_large"


class TooManyPagesError(ParserError):
    """The document exceeds the configured maximum page count."""

    code: ClassVar[str] = "too_many_pages"


class CorruptedPDFError(ParserError):
    """The file could not be parsed as a PDF."""

    code: ClassVar[str] = "corrupted_pdf"


class EncryptedPDFError(ParserError):
    """The PDF is password-protected and cannot be read."""

    code: ClassVar[str] = "encrypted_pdf"


class NoExtractableTextError(ParserError):
    """The PDF has no usable text layer.

    Typically a scanned or image-only paper. OCR fallback is tracked post-MVP;
    until then these are rejected explicitly rather than indexed as empty
    documents, which would silently poison retrieval.
    """

    code: ClassVar[str] = "no_extractable_text"
