"""API-key authentication on every route that is not health.

Security is MVP scope rather than deferred (``PRD.md`` §13), and this is the
smallest thing that is actually secure: one static key, presented as
``X-API-Key``, checked before the router runs.

**Middleware rather than a dependency.** A dependency has to be *remembered* on
each new route, and the failure mode of forgetting is an unauthenticated
endpoint that looks exactly like an authenticated one. Middleware inverts that:
a new route is protected by default, and exposing one is a deliberate edit to
the exempt list below.

**An unset key disables authentication.** That is what keeps an untouched
checkout runnable -- the same reasoning that makes Ollama the default provider.
It is announced loudly at startup rather than passing quietly, because
"unauthenticated because nobody configured a key" and "unauthenticated by
mistake" look identical from outside.

**Comparison is constant-time.** ``==`` on strings returns as soon as it finds a
differing byte, and that timing is measurable over enough requests.
``compare_digest`` is one call and removes the question.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable

from fastapi import status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from api.exceptions.handlers import error_response

__all__ = ["API_KEY_HEADER", "EXEMPT_PATHS", "ApiKeyMiddleware"]

API_KEY_HEADER = "X-API-Key"

EXEMPT_PATHS = frozenset(
    {
        "/v1/health",
        "/v1/ready",
        "/docs",
        "/redoc",
        "/openapi.json",
    }
)
"""Paths served without a key.

Health and readiness because a load balancer or container orchestrator probes
them before any credential is distributed, and a probe that needs a secret is a
probe that fails during exactly the incident it exists to detect. The
documentation routes because they describe the shape of the API, not its
contents -- and a developer who cannot read the docs cannot obtain a key either.
"""


class ApiKeyMiddleware(BaseHTTPMiddleware):
    """Rejects requests without a valid ``X-API-Key``.

    Args:
        app: The ASGI application to wrap.
        api_key: The expected key. ``None`` disables the check entirely.
    """

    def __init__(self, app: Callable[..., Awaitable[None]], *, api_key: str | None) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._api_key = api_key

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Check the key, or explain plainly which header is missing."""
        if self._api_key is None or _is_exempt(request.url.path):
            return await call_next(request)

        presented = request.headers.get(API_KEY_HEADER)
        if presented is None:
            return error_response(
                status.HTTP_401_UNAUTHORIZED,
                "unauthorized",
                f"Missing {API_KEY_HEADER} header.",
            )
        if not hmac.compare_digest(presented, self._api_key):
            return error_response(
                status.HTTP_401_UNAUTHORIZED,
                "unauthorized",
                f"Invalid {API_KEY_HEADER}.",
            )
        return await call_next(request)


def _is_exempt(path: str) -> bool:
    """Whether ``path`` is served without a key.

    Trailing slashes are normalised so ``/v1/health/`` cannot be used to reach a
    protected handler through an exempt-looking path.
    """
    return path.rstrip("/") in {exempt.rstrip("/") for exempt in EXEMPT_PATHS}
