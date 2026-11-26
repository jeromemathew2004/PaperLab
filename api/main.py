"""The application factory.

A factory rather than a module-level ``app = FastAPI()`` so a test can build an
isolated instance with its own settings and overrides. Uvicorn is pointed at
``api.main:app``, which is one call to the same factory -- there is no second
assembly path to keep in step.

**Middleware order is load-bearing.** Starlette runs middleware in the order it
is added, outermost first, so this file adds request logging, then CORS, then
rate limiting, then authentication. Request logging goes first so a request
CORS, the limiter, or auth rejects is still a request, and still worth a
correlation id and a logged outcome. Rate limiting sits *outside*
authentication deliberately: an unauthenticated flood should be refused by the
cheap counter rather than reach the key comparison, and the limiter falls back
to the client address when there is no key to identify by.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.config import ApiSettings
from api.dependencies import get_api_settings
from api.exceptions.handlers import register_exception_handlers
from api.logging_config import configure_logging
from api.middleware.auth import API_KEY_HEADER, ApiKeyMiddleware
from api.middleware.rate_limit import RateLimitMiddleware
from api.middleware.request_logging import RequestLoggingMiddleware
from api.routers import compare, evaluate, experiments, health, jobs, papers, query, review

__all__ = ["API_PREFIX", "app", "create_app"]

API_PREFIX = "/v1"
"""Every endpoint is versioned (``system_design_document.md`` §7)."""

logger = logging.getLogger(__name__)

configure_logging(get_api_settings().log_level)
"""Runs once, at import time -- before ``app = create_app()`` below, and
before anything else in the process can log. Not inside ``create_app`` itself:
that function also builds test apps (``tests/unit/api/conftest.py``), and
reconfiguring the root logger on every one of those would be a real, if
harmless, side effect worth avoiding."""


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Announce what the process is, and what it is not protecting.

    Deliberately does *not* validate the model provider or connect to Postgres.
    A process that refuses to start because Ollama is down cannot serve
    ``/v1/health``, cannot be inspected, and cannot report what is wrong -- and
    that is precisely the moment an operator needs it running. Readiness is what
    reports dependency failures, one dependency at a time.
    """
    settings: ApiSettings = application.state.settings
    if settings.api_key is None:
        logger.warning(
            "Starting with authentication DISABLED: no API_KEY is set, so every "
            "endpoint is open. Set API_KEY before exposing this beyond localhost."
        )
    settings.ensure_directories()
    yield


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    """Build the application.

    Args:
        settings: ``None`` reads :class:`~api.config.ApiSettings` from the
            environment. Passed explicitly by tests, which need a known key and
            a temporary upload directory.

    Returns:
        The configured application, routers mounted under ``/v1``.
    """
    resolved = settings or get_api_settings()

    application = FastAPI(
        title="Research RAG Platform",
        version="0.1.0",
        summary="Question answering over research papers, with citations and evaluation.",
        description=(
            "Endpoints are versioned under `/v1`. Every route except the health and "
            f"documentation paths requires an `{API_KEY_HEADER}` header when the server "
            "is started with an API key. Long-running operations return a job id; poll "
            "`GET /v1/jobs/{id}`. Errors share one envelope: "
            '`{"error": {"code", "message", "details"}}`.'
        ),
        lifespan=lifespan,
    )
    application.state.settings = resolved

    application.add_middleware(RequestLoggingMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(RateLimitMiddleware, limit=resolved.rate_limit_per_minute)
    application.add_middleware(ApiKeyMiddleware, api_key=resolved.api_key)

    register_exception_handlers(application)

    versioned = APIRouter(prefix=API_PREFIX)
    for router in (
        health.router,
        papers.router,
        query.router,
        review.router,
        compare.router,
        evaluate.router,
        experiments.router,
        jobs.router,
    ):
        versioned.include_router(router)
    application.include_router(versioned)

    return application


app = create_app()
"""The instance ``uvicorn api.main:app`` serves."""
