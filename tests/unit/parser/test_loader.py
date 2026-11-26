"""Unit tests for PDF loading and upload validation."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from core.parser import (
    CorruptedPDFError,
    EncryptedPDFError,
    FileTooLargeError,
    NoExtractableTextError,
    ParserError,
    PdfLoader,
    SectionKind,
    TooManyPagesError,
    UnsupportedFileTypeError,
    compute_checksum,
)
from tests.fixtures.pdf_builder import write_corrupted_pdf, write_paper_pdf


class TestSuccessfulLoad:
    def test_loads_all_pages_in_order(self, loader: PdfLoader, paper_pdf: Path) -> None:
        document = loader.load(paper_pdf)

        assert document.page_count == 3
        assert [page.number for page in document.pages] == [1, 2, 3]

    def test_extracts_page_text(self, loader: PdfLoader, paper_pdf: Path) -> None:
        document = loader.load(paper_pdf)

        assert "Attention Is All You Need" in document.pages[0].text
        assert "Model Architecture" in document.pages[1].text
        assert "BLEU" in document.pages[2].text

    def test_records_source_path(self, loader: PdfLoader, paper_pdf: Path) -> None:
        assert loader.load(paper_pdf).source_path == paper_pdf

    def test_parses_sections(self, loader: PdfLoader, paper_pdf: Path) -> None:
        document = loader.load(paper_pdf)

        kinds = {section.kind for section in document.sections}
        assert SectionKind.ABSTRACT in kinds
        assert SectionKind.INTRODUCTION in kinds
        assert SectionKind.CONCLUSION in kinds

    def test_extracts_metadata(self, loader: PdfLoader, paper_pdf: Path) -> None:
        document = loader.load(paper_pdf)

        assert document.metadata.title == "Attention Is All You Need"
        assert document.metadata.doi == "10.48550/arXiv.1706.03762"


class TestChecksum:
    def test_checksum_is_sha256_of_file_bytes(self, loader: PdfLoader, paper_pdf: Path) -> None:
        expected = hashlib.sha256(paper_pdf.read_bytes()).hexdigest()

        assert loader.load(paper_pdf).checksum == expected

    def test_identical_bytes_at_different_paths_share_a_checksum(
        self, loader: PdfLoader, paper_pdf: Path, tmp_path: Path
    ) -> None:
        """This is what makes re-uploading the same paper detectable."""
        copy = tmp_path / "renamed_copy.pdf"
        copy.write_bytes(paper_pdf.read_bytes())

        assert loader.load(copy).checksum == loader.load(paper_pdf).checksum

    def test_different_content_yields_different_checksum(
        self, loader: PdfLoader, paper_pdf: Path, tmp_path: Path
    ) -> None:
        other = write_paper_pdf(
            tmp_path / "other.pdf",
            pages=[("A Completely Different Paper", "Abstract", "x" * 300)],
        )

        assert loader.load(other).checksum != loader.load(paper_pdf).checksum

    def test_compute_checksum_is_stable(self) -> None:
        assert compute_checksum(b"abc") == hashlib.sha256(b"abc").hexdigest()


class TestFileValidation:
    def test_missing_file_is_rejected(self, loader: PdfLoader, tmp_path: Path) -> None:
        with pytest.raises(UnsupportedFileTypeError, match="No such file"):
            loader.load(tmp_path / "absent.pdf")

    def test_directory_is_rejected(self, loader: PdfLoader, tmp_path: Path) -> None:
        with pytest.raises(UnsupportedFileTypeError):
            loader.load(tmp_path)

    def test_non_pdf_extension_is_rejected(self, loader: PdfLoader, tmp_path: Path) -> None:
        text_file = tmp_path / "notes.txt"
        text_file.write_text("plain text, not a paper")

        with pytest.raises(UnsupportedFileTypeError, match="not a PDF"):
            loader.load(text_file)

    def test_extension_check_is_case_insensitive(self, loader: PdfLoader, tmp_path: Path) -> None:
        upper = write_paper_pdf(tmp_path / "PAPER.PDF")

        assert loader.load(upper).page_count == 3

    def test_oversized_file_is_rejected(self, paper_pdf: Path) -> None:
        tiny_limit = PdfLoader(max_file_size_mb=0.0001)

        with pytest.raises(FileTooLargeError, match="MB limit"):
            tiny_limit.load(paper_pdf)

    def test_size_is_checked_before_reading(
        self, paper_pdf: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A huge upload must be rejected without being pulled into memory."""

        def explode(self: Path) -> bytes:
            raise AssertionError("file bytes were read despite exceeding the size limit")

        monkeypatch.setattr(Path, "read_bytes", explode)

        with pytest.raises(FileTooLargeError):
            PdfLoader(max_file_size_mb=0.0001).load(paper_pdf)

    def test_too_many_pages_is_rejected(self, paper_pdf: Path) -> None:
        with pytest.raises(TooManyPagesError, match="3 pages"):
            PdfLoader(max_pages=2).load(paper_pdf)

    def test_page_limit_boundary_is_inclusive(self, paper_pdf: Path) -> None:
        assert PdfLoader(max_pages=3).load(paper_pdf).page_count == 3


class TestRejections:
    def test_corrupted_pdf_is_rejected(self, loader: PdfLoader, corrupted_pdf: Path) -> None:
        with pytest.raises(CorruptedPDFError):
            loader.load(corrupted_pdf)

    def test_missing_pdf_header_is_rejected(self, loader: PdfLoader, tmp_path: Path) -> None:
        headerless = write_corrupted_pdf(tmp_path / "headerless.pdf", keep_header=False)

        with pytest.raises(CorruptedPDFError, match="missing PDF header"):
            loader.load(headerless)

    def test_image_only_pdf_is_rejected(self, loader: PdfLoader, image_only_pdf: Path) -> None:
        with pytest.raises(NoExtractableTextError, match="scanned or image-only"):
            loader.load(image_only_pdf)

    def test_encrypted_pdf_is_rejected(self, loader: PdfLoader, encrypted_pdf: Path) -> None:
        with pytest.raises(EncryptedPDFError):
            loader.load(encrypted_pdf)

    def test_sparse_text_is_treated_as_scanned(self, loader: PdfLoader, tmp_path: Path) -> None:
        """A stray OCR artefact or page number must not pass as a text layer."""
        sparse = write_paper_pdf(tmp_path / "sparse.pdf", pages=[("12",), ("Fig. 1",)])

        with pytest.raises(NoExtractableTextError):
            loader.load(sparse)

    def test_text_threshold_is_configurable(self, tmp_path: Path) -> None:
        sparse = write_paper_pdf(tmp_path / "short.pdf", pages=[("A short note on retrieval.",)])

        assert PdfLoader(min_text_chars=10).load(sparse).page_count == 1

    @pytest.mark.parametrize(
        ("fixture_name", "expected_code"),
        [
            ("corrupted_pdf", "corrupted_pdf"),
            ("image_only_pdf", "no_extractable_text"),
            ("encrypted_pdf", "encrypted_pdf"),
        ],
    )
    def test_rejections_carry_a_stable_error_code(
        self,
        loader: PdfLoader,
        request: pytest.FixtureRequest,
        fixture_name: str,
        expected_code: str,
    ) -> None:
        """The API error envelope keys off these codes."""
        path: Path = request.getfixturevalue(fixture_name)

        with pytest.raises(ParserError) as exc_info:
            loader.load(path)

        assert exc_info.value.code == expected_code


class TestResilience:
    def test_one_unreadable_page_does_not_lose_the_document(
        self, loader: PdfLoader, paper_pdf: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import pypdf

        original = pypdf.PageObject.extract_text
        calls = {"n": 0}

        def flaky(self: pypdf.PageObject) -> str:
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("malformed content stream")
            return str(original(self))

        monkeypatch.setattr(pypdf.PageObject, "extract_text", flaky)
        document = loader.load(paper_pdf)

        assert document.page_count == 3
        assert document.pages[1].text == ""
        assert "Attention Is All You Need" in document.pages[0].text

    def test_nul_bytes_are_stripped_from_page_text(
        self, loader: PdfLoader, paper_pdf: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Some text layers contain them and PostgreSQL rejects them outright.
        Two real papers parsed and chunked cleanly, then failed to index with
        psycopg.DataError — after the whole embedding pass had been spent."""
        import pypdf

        body = "Clean text. " * 20
        monkeypatch.setattr(
            pypdf.PageObject, "extract_text", lambda self: body.replace("Clean", "Cle\x00an")
        )
        document = loader.load(paper_pdf)

        assert all("\x00" not in page.text for page in document.pages)
        assert document.pages[0].text == body


class TestConstructorValidation:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"max_file_size_mb": 0},
            {"max_file_size_mb": -1},
            {"max_pages": 0},
            {"min_text_chars": -1},
        ],
    )
    def test_invalid_limits_are_rejected(self, kwargs: dict[str, float]) -> None:
        with pytest.raises(ValueError):
            PdfLoader(**kwargs)  # type: ignore[arg-type]
