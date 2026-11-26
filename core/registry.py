"""Name-to-class registry for swappable pipeline components.

Every swappable component category (chunkers, embedders, retrievers, rerankers,
LLM providers, vector stores) registers its concrete implementations here under a
short string name. Configuration files then refer to implementations by that name
::

    # configs/default.yaml
    chunking: recursive
    embedding_model: bge-small

and the pipeline builder resolves them with :func:`get`, so adding a new
implementation never requires editing a central ``if/elif`` chain -- only
decorating the new class with :func:`register`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Literal, TypeVar

__all__ = ["Category", "RegistryError", "available", "categories", "get", "register"]

Category = Literal[
    "chunking",
    "embeddings",
    "vector_store",
    "retrieval",
    "reranking",
    "llm",
    "pipeline",
]
"""Component categories. Adding a category here is a deliberate architectural act:
it means a new interface (ABC) exists that has more than one implementation."""

T = TypeVar("T", bound=type)

_REGISTRY: dict[str, dict[str, type]] = {}


class RegistryError(Exception):
    """Raised when a registration conflicts or a lookup cannot be resolved."""


def register(category: Category, name: str) -> Callable[[T], T]:
    """Register a class under ``name`` within ``category``.

    Intended for use as a class decorator::

        @register("chunking", "recursive")
        class RecursiveChunker(Chunker):
            ...

    Args:
        category: The component category the class implements.
        name: Config-facing identifier, unique within the category.

    Returns:
        A decorator that records the class and returns it unchanged.

    Raises:
        RegistryError: If ``name`` is blank, or if a *different* class is already
            registered under the same ``(category, name)`` pair. Re-registering
            the identical class is a no-op so that module reloads (common in test
            runs and notebooks) do not fail.
    """
    if not name or not name.strip():
        raise RegistryError(f"Registration name for category {category!r} must be non-empty.")

    def decorator(cls: T) -> T:
        bucket = _REGISTRY.setdefault(category, {})
        existing = bucket.get(name)
        if existing is not None and existing is not cls:
            raise RegistryError(
                f"Cannot register {cls.__module__}.{cls.__qualname__} as "
                f"{category!r}/{name!r}: already registered to "
                f"{existing.__module__}.{existing.__qualname__}."
            )
        bucket[name] = cls
        return cls

    return decorator


def get(category: Category, name: str) -> type:
    """Look up a registered class by category and name.

    Args:
        category: The component category to search.
        name: The identifier the class was registered under.

    Returns:
        The registered class (not an instance -- the caller supplies constructor
        arguments, which differ per component).

    Raises:
        RegistryError: If the category or name is unknown. The message lists the
            valid options, because this error surfaces to users as a
            configuration mistake.
    """
    bucket = _REGISTRY.get(category)
    if not bucket:
        raise RegistryError(
            f"No implementations registered for category {category!r}. "
            f"Known categories: {sorted(_REGISTRY) or 'none'}."
        )
    try:
        return bucket[name]
    except KeyError:
        raise RegistryError(
            f"Unknown {category} implementation {name!r}. Available: {sorted(bucket)}."
        ) from None


def available(category: Category) -> list[str]:
    """Return the sorted names registered under ``category`` (empty if none).

    Used to populate the API's configuration-options endpoint and to render
    helpful errors, so an unknown category returns ``[]`` rather than raising.
    """
    return sorted(_REGISTRY.get(category, {}))


def categories() -> list[str]:
    """Return the sorted categories that currently have at least one registration."""
    return sorted(_REGISTRY)


@contextmanager
def _isolated() -> Iterator[None]:
    """Empty the registry for the duration of a block, then put it back.

    Test-support only -- never call from application code.

    Restoring is the whole point, and a bare ``clear()`` is why: registration
    happens as an *import side effect*, when the ``@register`` decorators run.
    A test that empties the registry and walks away cannot undo that, because
    the modules are already imported and will not re-register. Every later test
    in the session then sees an empty registry, and the failure surfaces far
    from its cause -- as "Available: []" in some unrelated file that happens to
    sort after the one that did the clearing.
    """
    saved = {category: dict(names) for category, names in _REGISTRY.items()}
    _REGISTRY.clear()
    try:
        yield
    finally:
        _REGISTRY.clear()
        _REGISTRY.update(saved)
