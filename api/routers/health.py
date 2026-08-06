"""Liveness, readiness, and what this process is configured as.

**Health and readiness are different questions and must not be merged.**
*Health* asks whether the process is alive: it touches nothing external, so an
orchestrator restarting on a failed health check never restarts a container
because a database was briefly slow. *Readiness* asks whether it can serve a
request right now: it checks the dependencies, so a load balancer stops sending
traffic to a process whose Postgres has gone away without killing it.

Both are unauthenticated (see :data:`~api.middleware.auth.EXEMPT_PATHS`): a
probe that needs a secret fails during exactly the incident it exists to detect.
Neither returns anything an unauthenticated caller should not see -- readiness
reports *which* dependency is down, never a URL or a credential.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from api.dependencies import ApiSettingsDep, AppSettingsDep, get_queue, get_session_factory
from core.registry import available
from core.services import configured_providers

__all__ = ["router"]

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """The process is running."""

    status: str = "ok"


class ReadinessResponse(BaseModel):
    """Whether each dependency can be reached."""

    ready: bool
    checks: dict[str, str] = Field(
        description="Per-dependency verdict: 'ok', or a short reason it is not."
    )


class ConfigResponse(BaseModel):
    """What this process is configured to do, and what else it could be.

    Reports the *active* configuration alongside the registered options, so a
    client can populate a strategy selector without a second endpoint and a
    reader can see at a glance why answers look the way they do.
    """

    embedding_model: str
    retriever: str
    reranker: str | None
    llm_provider: str
    llm_model: str | None = Field(
        default=None,
        description="The configured model, or null when the provider's own free-tier "
        "default is in use.",
    )
    pipeline: str
    available: dict[str, list[str]]
    llm_providers: dict[str, bool] = Field(
        default_factory=dict,
        description="Every registered provider mapped to whether its credentials are "
        "present. Only the True ones can answer, so a client should offer only those. "
        "Reports presence, never the key itself.",
    )


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
def health() -> HealthResponse:
    """Report that the process is up. Touches nothing external."""
    return HealthResponse()


@router.get("/ready", response_model=ReadinessResponse, summary="Readiness probe")
def ready(response: Response) -> ReadinessResponse:
    """Check every dependency a request needs, and say which are unavailable.

    Returns 503 when any check fails, so an orchestrator can act on the status
    code alone, with the body explaining which one for a human reading it.
    """
    checks = {"database": _check_database(), "queue": _check_queue()}
    is_ready = all(verdict == "ok" for verdict in checks.values())
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(ready=is_ready, checks=checks)


@router.get("/config", response_model=ConfigResponse, summary="Active pipeline configuration")
def config(app_settings: AppSettingsDep, api_settings: ApiSettingsDep) -> ConfigResponse:
    """Report the configuration this process is running."""
    _ = api_settings  # Server settings are deliberately not exposed: they are secrets.
    return ConfigResponse(
        embedding_model=app_settings.embedding_model,
        retriever=app_settings.retriever,
        reranker=app_settings.reranker,
        llm_provider=app_settings.llm_provider,
        llm_model=app_settings.llm_model,
        pipeline=app_settings.pipeline,
        available={
            category: available(category)  # type: ignore[arg-type]
            for category in ("chunking", "embeddings", "retrieval", "reranking", "llm", "pipeline")
        },
        llm_providers=configured_providers(),
    )


def _check_database() -> str:
    """Round-trip the cheapest possible query."""
    return _verdict(lambda: _select_one())


def _check_queue() -> str:
    """Ping Redis, which is what tells a queued job from a lost one."""
    return _verdict(lambda: get_queue().connection.ping())


def _select_one() -> None:
    with get_session_factory()() as session:
        session.execute(text("SELECT 1"))


def _verdict(check: Any) -> str:
    """Run a check, reducing any failure to a short reason.

    Broad by intent: a readiness probe reports *that* a dependency is
    unreachable, and every way of being unreachable is the same answer. The type
    name is enough to distinguish a refused connection from an auth failure
    while leaking neither host nor credential.
    """
    try:
        check()
    except Exception as error:  # noqa: BLE001 - see the docstring
        return f"unavailable: {type(error).__name__}"
    return "ok"
