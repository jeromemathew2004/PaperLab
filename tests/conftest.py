"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.parser import PdfLoader
from tests.fixtures.pdf_builder import (
    write_corrupted_pdf,
    write_encrypted_pdf,
    write_image_only_pdf,
    write_paper_pdf,
)


@pytest.fixture
def loader() -> PdfLoader:
    """A loader with production defaults."""
    return PdfLoader()


@pytest.fixture
def paper_pdf(tmp_path: Path) -> Path:
    """A three-page paper with no PDF info dictionary.

    Forces metadata extraction down the text-heuristic path.
    """
    return write_paper_pdf(tmp_path / "paper.pdf")


@pytest.fixture
def paper_pdf_with_info(tmp_path: Path) -> Path:
    """The same paper, with a fully populated PDF info dictionary."""
    return write_paper_pdf(
        tmp_path / "paper_with_info.pdf",
        title="Attention Is All You Need",
        author="Ashish Vaswani; Noam Shazeer; Niki Parmar",
        subject="A sequence transduction model based entirely on attention mechanisms.",
        keywords="attention, transformer, sequence modeling",
    )


@pytest.fixture
def image_only_pdf(tmp_path: Path) -> Path:
    """Stands in for a scanned paper: shapes only, no text layer."""
    return write_image_only_pdf(tmp_path / "scanned.pdf")


@pytest.fixture
def encrypted_pdf(tmp_path: Path) -> Path:
    return write_encrypted_pdf(tmp_path / "encrypted.pdf")


@pytest.fixture
def corrupted_pdf(tmp_path: Path) -> Path:
    return write_corrupted_pdf(tmp_path / "corrupted.pdf")
