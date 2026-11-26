"""Builders for synthetic PDF fixtures.

Fixtures are generated at test time rather than committed as binaries: the text
that assertions depend on stays visible in the source, and the repository does
not accumulate opaque blobs. Real-world PDF layouts (two-column, ligature-heavy)
are exercised separately by integration tests against actual papers.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from reportlab.lib import pdfencrypt
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

__all__ = [
    "PAPER_PAGES",
    "write_corrupted_pdf",
    "write_encrypted_pdf",
    "write_image_only_pdf",
    "write_paper_pdf",
]

# A miniature paper with the structure the parser is expected to recover:
# title block, abstract, keywords, numbered sections, and references.
PAPER_PAGES: tuple[tuple[str, ...], ...] = (
    (
        "Attention Is All You Need",
        "Ashish Vaswani, Noam Shazeer, Niki Parmar",
        "Google Brain, Mountain View",
        "arXiv:1706.03762v5 [cs.CL] 6 Dec 2017",
        "Abstract",
        "The dominant sequence transduction models are based on complex recurrent",
        "or convolutional neural networks in an encoder-decoder configuration.",
        "Keywords: attention, transformer, sequence modeling",
        "1 Introduction",
        "Recurrent neural networks have been firmly established as state of the art",
        "approaches in sequence modeling and transduction problems.",
        "doi:10.48550/arXiv.1706.03762",
    ),
    (
        "2 Background",
        "The goal of reducing sequential computation forms the foundation of prior",
        "work such as the Extended Neural GPU and ByteNet.",
        "3 Model Architecture",
        "Most competitive neural sequence transduction models have an encoder-decoder",
        "structure built from stacked self-attention layers.",
        "3.1 Encoder and Decoder Stacks",
        "The encoder is composed of a stack of six identical layers.",
    ),
    (
        "4 Results",
        "Our model reaches 28.4 BLEU on the English-to-German translation task,",
        "improving over previously reported ensembles.",
        "5 Conclusion",
        "We presented the Transformer, a sequence transduction model based entirely",
        "on attention, and showed that it trains faster than recurrent baselines.",
        "References",
        "Bahdanau et al. Neural machine translation by jointly learning to align.",
    ),
)


def write_paper_pdf(
    path: Path,
    *,
    pages: Sequence[Iterable[str]] = PAPER_PAGES,
    title: str | None = None,
    author: str | None = None,
    subject: str | None = None,
    keywords: str | None = None,
) -> Path:
    """Write a text-based PDF, one ``drawString`` per line.

    Args:
        path: Destination file.
        pages: Lines to draw, grouped per page.
        title: ``/Title`` info-dict entry. Omitted when ``None``, which is how
            the title-from-text heuristic gets exercised.
        author: ``/Author`` info-dict entry.
        subject: ``/Subject`` info-dict entry.
        keywords: ``/Keywords`` info-dict entry.

    Returns:
        ``path``, for convenient chaining in fixtures.
    """
    pdf = canvas.Canvas(str(path), pagesize=letter)
    if title is not None:
        pdf.setTitle(title)
    if author is not None:
        pdf.setAuthor(author)
    if subject is not None:
        pdf.setSubject(subject)
    if keywords is not None:
        pdf.setKeywords(keywords)

    for page_lines in pages:
        y = 720
        for line in page_lines:
            pdf.drawString(72, y, line)
            y -= 18
        pdf.showPage()
    pdf.save()
    return path


def write_image_only_pdf(path: Path, *, page_count: int = 2) -> Path:
    """Write a PDF containing only vector shapes -- no text layer at all.

    Stands in for a scanned paper, which must be rejected rather than indexed as
    an empty document.
    """
    pdf = canvas.Canvas(str(path), pagesize=letter)
    for _ in range(page_count):
        pdf.rect(72, 400, 400, 300, fill=1)
        pdf.circle(300, 250, 80, fill=1)
        pdf.showPage()
    pdf.save()
    return path


def write_encrypted_pdf(path: Path, *, password: str = "secret") -> Path:
    """Write a password-protected PDF."""
    encryption = pdfencrypt.StandardEncryption(password, canPrint=0)
    pdf = canvas.Canvas(str(path), pagesize=letter, encrypt=encryption)
    pdf.drawString(72, 720, "Confidential manuscript under review.")
    pdf.showPage()
    pdf.save()
    return path


def write_corrupted_pdf(path: Path, *, keep_header: bool = True) -> Path:
    """Write bytes that are not a readable PDF.

    Args:
        path: Destination file.
        keep_header: When ``True`` the file starts with ``%PDF`` and fails inside
            pypdf; when ``False`` it fails the magic-byte check first. Both paths
            must surface the same rejection to the user.
    """
    header = b"%PDF-1.4\n" if keep_header else b""
    path.write_bytes(header + b"this is not really a PDF body \x00\x01\x02" * 20)
    return path
