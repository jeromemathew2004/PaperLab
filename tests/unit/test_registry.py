"""Unit tests for the component registry."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from core import registry
from core.registry import RegistryError


@pytest.fixture(autouse=True)
def clean_registry() -> Iterator[None]:
    """Isolate each test from real registrations and from each other.

    Restores the real registry afterwards. It previously cleared on the way out
    instead, which left the whole session with an empty registry: registrations
    are import side effects, so nothing re-creates them once the modules are
    loaded. Every test file sorting after this one then failed on
    ``Available: []``, a long way from the cause.
    """
    with registry._isolated():
        yield


def test_register_then_get_returns_the_class() -> None:
    @registry.register("chunking", "recursive")
    class RecursiveChunker:
        pass

    assert registry.get("chunking", "recursive") is RecursiveChunker


def test_register_returns_the_class_unchanged() -> None:
    """The decorator must not wrap or replace the decorated class."""

    class Original:
        pass

    decorated = registry.register("embeddings", "bge-small")(Original)

    assert decorated is Original


def test_same_name_in_different_categories_do_not_collide() -> None:
    @registry.register("retrieval", "hybrid")
    class HybridRetriever:
        pass

    @registry.register("reranking", "hybrid")
    class HybridReranker:
        pass

    assert registry.get("retrieval", "hybrid") is HybridRetriever
    assert registry.get("reranking", "hybrid") is HybridReranker


def test_duplicate_name_with_different_class_raises() -> None:
    @registry.register("llm", "ollama")
    class First:
        pass

    with pytest.raises(RegistryError, match="already registered"):

        @registry.register("llm", "ollama")
        class Second:
            pass

    assert registry.get("llm", "ollama") is First


def test_reregistering_the_identical_class_is_idempotent() -> None:
    """Module reloads (test runs, notebooks) must not break registration."""

    class Chunker:
        pass

    registry.register("chunking", "recursive")(Chunker)
    registry.register("chunking", "recursive")(Chunker)

    assert registry.get("chunking", "recursive") is Chunker


@pytest.mark.parametrize("name", ["", "   "])
def test_blank_name_raises(name: str) -> None:
    with pytest.raises(RegistryError, match="non-empty"):
        registry.register("chunking", name)


def test_get_unknown_name_lists_available_options() -> None:
    @registry.register("embeddings", "bge-small")
    class BgeSmall:
        pass

    @registry.register("embeddings", "e5-base")
    class E5Base:
        pass

    with pytest.raises(RegistryError) as exc_info:
        registry.get("embeddings", "bge-larg")  # typo, as a user would make it

    message = str(exc_info.value)
    assert "bge-small" in message
    assert "e5-base" in message


def test_get_unknown_category_raises() -> None:
    with pytest.raises(RegistryError, match="No implementations registered"):
        registry.get("vector_store", "chromadb")


def test_available_is_sorted() -> None:
    for name in ("hybrid", "bm25", "dense"):
        registry.register("retrieval", name)(type(name, (), {}))

    assert registry.available("retrieval") == ["bm25", "dense", "hybrid"]


def test_available_for_unknown_category_returns_empty_list() -> None:
    """Feeds the API's config-options endpoint, so it must not raise."""
    assert registry.available("reranking") == []


def test_categories_lists_only_populated_categories() -> None:
    registry.register("chunking", "recursive")(type("C", (), {}))
    registry.register("llm", "ollama")(type("L", (), {}))

    assert registry.categories() == ["chunking", "llm"]
