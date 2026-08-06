"""Getting an uploaded file onto disk safely, and nothing beyond that.

Ingestion itself is :class:`~core.ingestion.IngestionService`, run by a worker.
What is genuinely HTTP-specific -- and therefore here -- is the handling of an
``UploadFile``: enforcing the size limit while reading it, refusing a filename
that is not a filename, and choosing a storage name that cannot collide.

**The size limit is enforced as the file is read, not after.** ``UploadFile``
does not know its length in advance and a ``Content-Length`` header is a claim,
not a fact. Reading in chunks and stopping at the limit is what makes a 2 GB
upload cost 50 MB of I/O rather than 2 GB of it.

**The stored name is the checksum, not the uploaded name.** An uploaded name is
attacker-controlled: ``../../etc/x``, a name that differs only by case on a
case-insensitive filesystem, a 4000-character name, a Windows device name.
Deriving the path from the SHA-256 removes every one of those questions at once,
and it makes storage naturally deduplicated -- the same paper uploaded twice
occupies one file. The original name is still recorded, on the job.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from api.exceptions.handlers import ValidationFailedError

__all__ = ["MAX_FILENAME_LENGTH", "PDF_MAGIC", "StoredUpload", "store_upload"]

PDF_MAGIC = b"%PDF"
"""What a PDF starts with. Checked here as well as in the parser so a file that
is not a PDF is refused at the door rather than by a worker a minute later."""

MAX_FILENAME_LENGTH = 255
_READ_CHUNK = 1024 * 1024
_BYTES_PER_MB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class StoredUpload:
    """An upload that made it to disk."""

    path: Path
    filename: str
    """The name the client sent, sanitised for display. Not the path."""

    checksum: str
    size_bytes: int


async def store_upload(
    upload: UploadFile,
    *,
    directory: Path,
    max_mb: float,
) -> StoredUpload:
    """Validate an uploaded PDF and write it under its checksum.

    Args:
        upload: The multipart file.
        directory: Where to write it. Created if absent.
        max_mb: Reject anything larger.

    Returns:
        Where it landed, with the checksum ingestion will deduplicate on.

    Raises:
        ValidationFailedError: If the filename is missing or absurd, the file is
            empty, it is not a PDF, or it exceeds ``max_mb``. Nothing is left on
            disk in any of those cases -- a rejected upload that still consumed
            storage is a denial-of-service primitive.
    """
    filename = _safe_filename(upload.filename)
    limit = int(max_mb * _BYTES_PER_MB)

    digest = hashlib.sha256()
    size = 0
    directory.mkdir(parents=True, exist_ok=True)
    # Written to a temporary name first so a rejected upload never leaves a
    # partial file where a checksum-named one is expected to be complete.
    staging = directory / f".incoming-{id(upload):x}.part"
    try:
        with staging.open("wb") as sink:
            while chunk := await upload.read(_READ_CHUNK):
                size += len(chunk)
                if size > limit:
                    raise ValidationFailedError(
                        f"Upload exceeds the {max_mb:g} MB limit.",
                        details={"limit_mb": max_mb},
                    )
                if size == len(chunk) and not chunk.startswith(PDF_MAGIC):
                    raise ValidationFailedError(
                        f"{filename} is not a PDF: it does not begin with %PDF.",
                        details={"filename": filename},
                    )
                digest.update(chunk)
                sink.write(chunk)
        if size == 0:
            raise ValidationFailedError(f"{filename} is empty.", details={"filename": filename})

        checksum = digest.hexdigest()
        destination = directory / f"{checksum}.pdf"
        staging.replace(destination)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise

    return StoredUpload(path=destination, filename=filename, checksum=checksum, size_bytes=size)


def _safe_filename(raw: str | None) -> str:
    """Reduce a client-supplied name to something safe to record and display.

    The result is never used to build a path -- see the module docstring -- so
    this only has to be safe to *store and show*: no directory components, no
    control characters, bounded length.
    """
    if raw is None or not raw.strip():
        raise ValidationFailedError("The upload has no filename.")
    name = Path(raw.replace("\\", "/")).name.strip()
    name = "".join(character for character in name if character.isprintable())
    if not name or name in {".", ".."}:
        raise ValidationFailedError(f"{raw!r} is not a usable filename.")
    if len(name) > MAX_FILENAME_LENGTH:
        raise ValidationFailedError(
            f"Filename is longer than {MAX_FILENAME_LENGTH} characters.",
            details={"length": len(name)},
        )
    return name
