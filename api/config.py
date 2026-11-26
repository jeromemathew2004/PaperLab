"""Settings the HTTP layer needs, and that the engine does not.

Separate from :class:`~core.services.AppSettings` on purpose: that one describes
*the platform* -- which embedder, which retriever, which model -- and is read by
the CLI and the workers too. This one describes *the server* -- who may call it,
from where, and how often. A worker process has no business carrying an API key,
and a CLI user has no business needing one.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["ApiSettings"]


class ApiSettings(BaseSettings):
    """Server configuration, read from the environment (and ``.env``)."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", env_file=".env")

    api_key: str | None = Field(
        default=None,
        description="The single static key callers must present as X-API-Key. "
        "Unset disables authentication, which is what makes an untouched "
        "checkout runnable -- and is why an unset key is logged as a warning at "
        "startup rather than passing silently.",
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"],
        description="Browser origins allowed to call the API. The Next.js dev "
        "server by default; a wildcard is deliberately not the default, because "
        "an API key in a browser is only as private as the origins that may read it.",
    )

    upload_dir: Path = Field(
        default=Path("data/uploads"),
        description="Where uploaded PDFs are written before a worker ingests "
        "them. Under data/ with every other generated artefact, so 'delete the "
        "generated state' stays one safe action.",
    )
    max_upload_mb: float = Field(
        default=50.0,
        description="Reject uploads larger than this. Mirrors the parser's own "
        "limit so a file is refused at the door rather than after it has been "
        "written to disk and handed to a worker.",
    )

    rate_limit_per_minute: int = Field(
        default=30,
        description="Requests per API key per minute on routes that call an LLM. "
        "Only those routes: listing papers costs a database round trip, while a "
        "query costs a model call, and one limit for both would be either too "
        "tight for browsing or too loose for generation.",
    )

    log_level: str = Field(
        default="INFO",
        description="Root logger level for the structured (JSON) request logs "
        "configured at startup (api/logging_config.py). DEBUG is noisy in normal "
        "operation but is what surfaces per-retriever timing already logged at "
        "that level in core/.",
    )

    page_size: int = Field(default=20, description="Default items per page on list endpoints.")
    max_page_size: int = Field(
        default=100,
        description="Ceiling on limit=, so a client cannot ask for a whole corpus in one "
        "response and turn a list endpoint into an availability problem.",
    )

    def ensure_directories(self) -> None:
        """Create the upload directory if it does not exist."""
        self.upload_dir.mkdir(parents=True, exist_ok=True)
