"""Unit tests for the Chunk model and chunk id derivation."""

from __future__ import annotations

import pytest

from core.chunking import Chunk, make_chunk_id
from core.parser import SectionKind

CHECKSUM = "a" * 64


def build_chunk(**overrides: object) -> Chunk:
    """A valid chunk, with fields overridable per test."""
    fields: dict[str, object] = {
        "id": make_chunk_id(CHECKSUM, 0),
        "document_checksum": CHECKSUM,
        "index": 0,
        "text": "Retrieval augmented generation grounds answers in sources.",
        "page_number": 1,
        "section": SectionKind.INTRODUCTION,
        "section_title": "1 Introduction",
    }
    fields.update(overrides)
    return Chunk(**fields)  # type: ignore[arg-type]


class TestMakeChunkId:
    def test_id_combines_checksum_prefix_and_padded_index(self) -> None:
        assert make_chunk_id(CHECKSUM, 7) == f"{'a' * 16}-0007"

    def test_id_is_deterministic(self) -> None:
        assert make_chunk_id(CHECKSUM, 3) == make_chunk_id(CHECKSUM, 3)

    def test_ids_differ_per_index(self) -> None:
        assert make_chunk_id(CHECKSUM, 0) != make_chunk_id(CHECKSUM, 1)

    def test_ids_differ_per_document(self) -> None:
        assert make_chunk_id(CHECKSUM, 0) != make_chunk_id("b" * 64, 0)

    def test_large_index_is_not_truncated(self) -> None:
        assert make_chunk_id(CHECKSUM, 12345).endswith("-12345")

    def test_negative_index_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="must not be negative"):
            make_chunk_id(CHECKSUM, -1)

    def test_short_checksum_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="too short"):
            make_chunk_id("abc", 0)


class TestChunk:
    def test_char_count_reports_text_length(self) -> None:
        assert build_chunk(text="12345").char_count == 5

    def test_chunk_is_immutable(self) -> None:
        chunk = build_chunk()
        with pytest.raises(AttributeError):
            chunk.text = "rewritten"  # type: ignore[misc]

    def test_negative_index_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="index must not be negative"):
            build_chunk(index=-1)

    def test_zero_page_number_is_rejected(self) -> None:
        """Pages are 1-indexed to match what a reader sees in a PDF viewer."""
        with pytest.raises(ValueError, match="1-indexed"):
            build_chunk(page_number=0)
