"""Unit tests for the collection-naming rules shared by every vector-store backend.

The logical/physical split is the whole point of these functions: the project
promises ``{embedding_model}::{version}`` everywhere a name is shown, while
ChromaDB rejects ``::`` outright. These tests pin both halves and the mapping
between them, since a silent change to either would either break the documented
contract or start throwing at collection-creation time.
"""

from __future__ import annotations

import pytest

from core.retrieval.vector_store import (
    DEFAULT_INDEX_VERSION,
    LOGICAL_NAME_SEPARATOR,
    logical_collection_name,
    physical_collection_name,
)


class TestLogicalCollectionName:
    def test_joins_model_and_version(self) -> None:
        assert logical_collection_name("bge-small", "v1") == "bge-small::v1"

    def test_version_defaults(self) -> None:
        assert logical_collection_name("bge-small") == f"bge-small::{DEFAULT_INDEX_VERSION}"

    def test_uses_the_documented_separator(self) -> None:
        assert LOGICAL_NAME_SEPARATOR in logical_collection_name("e5-base", "v2")

    @pytest.mark.parametrize("model", ["", "   "])
    def test_rejects_empty_model(self, model: str) -> None:
        with pytest.raises(ValueError, match="embedding_model"):
            logical_collection_name(model, "v1")

    @pytest.mark.parametrize("version", ["", "   "])
    def test_rejects_empty_version(self, version: str) -> None:
        with pytest.raises(ValueError, match="version"):
            logical_collection_name("bge-small", version)

    def test_rejects_separator_inside_a_part(self) -> None:
        """Otherwise the name could not be split back into its two halves."""
        with pytest.raises(ValueError, match="must not contain"):
            logical_collection_name("bge::small", "v1")


class TestPhysicalCollectionName:
    def test_replaces_the_illegal_separator(self) -> None:
        assert physical_collection_name("bge-small::v1") == "bge-small__v1"

    def test_preserves_already_legal_characters(self) -> None:
        """Dots, dashes and underscores are legal to Chroma and must survive."""
        assert physical_collection_name("e5-base.v2_x") == "e5-base.v2_x"

    def test_trims_non_alphanumeric_edges(self) -> None:
        """Chroma requires the first and last characters to be alphanumeric."""
        assert physical_collection_name("::model::") == "model"

    def test_pads_names_below_the_minimum_length(self) -> None:
        """Chroma rejects names under 3 characters, so a short one is padded, not refused."""
        assert physical_collection_name("ab") == "ab0"

    def test_does_not_pad_a_name_already_long_enough(self) -> None:
        """ "a::b" sanitizes to 4 characters, so padding must not fire."""
        assert physical_collection_name("a::b") == "a__b"

    @pytest.mark.parametrize("name", ["", "   "])
    def test_rejects_empty_input(self, name: str) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            physical_collection_name(name)

    def test_rejects_a_name_with_nothing_to_anchor_on(self) -> None:
        with pytest.raises(ValueError, match="no alphanumeric"):
            physical_collection_name("::__::")

    @pytest.mark.parametrize(
        "model,version",
        [("bge-small", "v1"), ("e5-base", "v2"), ("model.name", "2026-08-05")],
    )
    def test_output_is_always_chroma_legal(self, model: str, version: str) -> None:
        """The mapping's contract: whatever goes in, Chroma will accept what comes out."""
        name = physical_collection_name(logical_collection_name(model, version))
        assert 3 <= len(name) <= 512
        assert name[0].isalnum() and name[-1].isalnum()
        assert all(char.isalnum() or char in "._-" for char in name)

    def test_distinct_logical_names_stay_distinct(self) -> None:
        """Sanitizing must not collapse two models into one collection."""
        a = physical_collection_name(logical_collection_name("bge-small", "v1"))
        b = physical_collection_name(logical_collection_name("e5-base", "v1"))
        c = physical_collection_name(logical_collection_name("bge-small", "v2"))
        assert len({a, b, c}) == 3
