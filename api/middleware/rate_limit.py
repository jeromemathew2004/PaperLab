"""A fixed-window rate limit, on the routes that cost a model call.

**Only those routes.** Listing papers costs a database round trip; answering a
question costs one or more LLM calls and, on a metered provider, real money. One
limit for both would be either too tight for browsing or too loose for
generation, so the limited paths are named explicitly.

**Fixed window, in process memory.** The triage order in ``docs/build-plan.md``
pre-agreed this shape: a minimal fixed-window limiter, not a sliding log or a
token bucket, and not Redis-backed. Its known weakness is the boundary -- a
caller can spend a full window's budget at the end of one minute and again at
the start of the next -- which matters for an abusive client and not for the
cost control this exists to be. Being in-process also means the limit is
per-worker rather than per-cluster; both are recorded here rather than
discovered later, and both are fixed by moving the counter into Redis when there
is more than one process to coordinate.

Identity is the API key when there is one and the client address otherwise, so a
deployment without authentication still gets a limit rather than none.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable

from fastapi import status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from api.exceptions.handlers import error_response
from api.middleware.auth import API_KEY_HEADER

__all__ = ["DEFAULT_LIMITED_PREFIXES", "RateLimitMiddleware"]

DEFAULT_LIMITED_PREFIXES = ("/v1/query", "/v1/literature-review", "/v1/compare", "/v1/evaluate")
"""Path prefixes that reach an LLM. Prefixes rather than exact paths so a
sub-route added later (``/v1/query/stream``) is limited by default."""

_WINDOW_SECONDS = 60.0


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Caps requests per caller per minute on LLM-calling routes.

    Args:
        app: The ASGI application to wrap.
        limit: Requests allowed per caller per minute. Must be at least 1 -- a
            limit of zero would refuse every request, which is a misconfiguration
            rather than a very strict policy.
        limited_prefixes: Paths this applies to.

    Raises:
        ValueError: If ``limit`` is less than 1.
    """

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        *,
        limit: int,
        limited_prefixes: Iterable[str] = DEFAULT_LIMITED_PREFIXES,
    ) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        if limit < 1:
            raise ValueError(f"Rate limit must be at least 1 request per minute; got {limit}.")
        self._limit = limit
        self._prefixes = tuple(limited_prefixes)
        self._windows: dict[str, tuple[float, int]] = defaultdict(lambda: (0.0, 0))

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Count the request, or refuse it with a ``Retry-After``."""
        if not request.url.path.startswith(self._prefixes):
            return await call_next(request)

        allowed, retry_after = self._consume(_identify(request))
        if not allowed:
            response = error_response(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "rate_limited",
                f"Rate limit of {self._limit} requests per minute exceeded.",
                details={"retry_after_seconds": retry_after},
            )
            # Without this header a client has to guess, and guessing clients
            # retry immediately -- which is the traffic the limit is refusing.
            response.headers["Retry-After"] = str(retry_after)
            return response
        return await call_next(request)

    def _consume(self, identity: str) -> tuple[bool, int]:
        """Record one request, returning whether it is allowed and when to retry."""
        now = time.monotonic()
        window_start, count = self._windows[identity]
        if now - window_start >= _WINDOW_SECONDS:
            self._windows[identity] = (now, 1)
            return True, 0
        if count >= self._limit:
            return False, max(1, int(_WINDOW_SECONDS - (now - window_start)) + 1)
        self._windows[identity] = (window_start, count + 1)
        return True, 0


def _identify(request: Request) -> str:
    """Who is being limited: the API key, or the client address without one."""
    key = request.headers.get(API_KEY_HEADER)
    if key:
        return f"key:{key}"
    client = request.client
    return f"ip:{client.host if client else 'unknown'}"
