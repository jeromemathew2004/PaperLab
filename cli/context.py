"""Turning command-line flags into :class:`~core.services.AppSettings`.

The precedence every command shares: an explicit flag beats an environment
variable beats the built-in default. Kept here rather than repeated per command
so a new command inherits the same rules by calling one function, and so
"where did this path come from?" has one answer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.services import AppSettings

__all__ = ["resolve_settings"]


def resolve_settings(
    *,
    chroma_dir: Path | None = None,
    papers_dir: Path | None = None,
    embedding_model: str | None = None,
    retriever: str | None = None,
    reranker: str | None = None,
    llm_model: str | None = None,
    pipeline: str | None = None,
    create_directories: bool = True,
) -> AppSettings:
    """Build settings from the environment, overridden by any flags given.

    Args:
        chroma_dir: Overrides ``CHROMA_DIR``.
        papers_dir: Overrides ``PAPERS_DIR``.
        embedding_model: Overrides ``EMBEDDING_MODEL``.
        retriever: Overrides ``RETRIEVER``.
        reranker: Overrides ``RERANKER``.
        llm_model: Overrides ``LLM_MODEL``.
        pipeline: Overrides ``PIPELINE``.
        create_directories: Create the configured directories if absent. A first
            run should not fail on a directory the user was never told to make.

    Returns:
        Resolved settings. ``None`` overrides are omitted rather than applied,
        so an unset flag genuinely defers to the environment instead of
        overwriting it with a null.
    """
    # Typed loosely on purpose: the values are heterogeneous and Pydantic, not
    # mypy, is what validates them on the way into AppSettings.
    overrides: dict[str, Any] = {
        "chroma_dir": chroma_dir,
        "papers_dir": papers_dir,
        "embedding_model": embedding_model,
        "retriever": retriever,
        "reranker": reranker,
        "llm_model": llm_model,
        "pipeline": pipeline,
    }
    settings = AppSettings(**{k: v for k, v in overrides.items() if v is not None})
    if create_directories:
        settings.ensure_directories()
    return settings
