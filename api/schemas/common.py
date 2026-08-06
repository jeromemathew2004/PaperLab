"""Shapes every endpoint shares: the error envelope and a page of results."""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

__all__ = ["ErrorBody", "ErrorEnvelope", "Page"]

ItemT = TypeVar("ItemT")


class ErrorBody(BaseModel):
    """The contents of an error response."""

    code: str = Field(description="Stable machine-readable identifier, safe to branch on.")
    message: str = Field(
        description="Human-readable explanation. Wording may change; code will not."
    )
    details: Any | None = Field(default=None, description="Structured context, when there is any.")


class ErrorEnvelope(BaseModel):
    """``{"error": {...}}`` -- the one error shape, per system design §7.

    Declared as a model even though the handlers build their JSON directly, so
    it appears in the OpenAPI document: an error format a client has to
    discover by causing an error is not a contract.
    """

    error: ErrorBody


class Page(BaseModel, Generic[ItemT]):
    """A slice of a list, with enough context to ask for the next one.

    ``total`` is included because a client showing "12 of 340" cannot compute it
    from a page, and because without it there is no way to tell a last page from
    a page that happens to be short.
    """

    items: list[ItemT]
    total: int = Field(ge=0, description="Matching items in total, not in this page.")
    limit: int = Field(ge=1, description="Page size that was applied.")
    offset: int = Field(ge=0, description="Items skipped before this page.")
