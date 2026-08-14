"""Assigns a correlation id to every request and logs its lifecycle.

Structured, not free-text (``PRD.md`` §9): every log line emitted anywhere
during a request's handling -- not just the two this middleware itself
writes -- carries the same ``request_id``, via a context variable a logging
filter reads (:mod:`api.logging_config`). That is what makes "what happened
for request X" a single grep across otherwise-interleaved concurrent
requests' log lines, rather than a guess.

Added first, before CORS (``api/main.py``): a request rejected by CORS, the
rate limiter, or auth is still a request, and still worth a correlation id
and a logged outcome.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

__all__ = ["REQUEST_ID_HEADER", "RequestIdFilter", "RequestLoggingMiddleware", "current_request_id"]

REQUEST_ID_HEADER = "X-Request-ID"

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

logger = logging.getLogger(__name__)


def current_request_id() -> str | None:
    """The active request's id, or ``None`` outside of one (a CLI run, a worker job)."""
    return _request_id.get()


class RequestIdFilter(logging.Filter):
    """Injects the active request id into every log record, from any logger.

    Attached once, to the root logger's handler (see
    :func:`api.logging_config.configure_logging`), which is what lets a
    module with no idea a request even exists -- ``core/retrieval/corpus.py``,
    say -- still have its log lines correlated, without threading a request
    id through every function signature.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id() or "-"
        return True


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Assigns a request id, logs start/completion/failure, and echoes it back.

    Honours an incoming ``X-Request-ID`` if a caller (or a reverse proxy in
    front of this process) already set one, rather than always minting a new
    one -- that is what lets a trace id survive a hop across services instead
    of resetting at this one.

    Args:
        app: The ASGI application to wrap.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        token = _request_id.set(request_id)
        started = time.monotonic()
        try:
            logger.info(
                "request started",
                extra={"http_method": request.method, "http_path": request.url.path},
            )
            try:
                response = await call_next(request)
            except Exception:
                logger.exception(
                    "request failed",
                    extra={
                        "http_method": request.method,
                        "http_path": request.url.path,
                        "duration_ms": _elapsed_ms(started),
                    },
                )
                raise
            logger.info(
                "request completed",
                extra={
                    "http_method": request.method,
                    "http_path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": _elapsed_ms(started),
                },
            )
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            # After all of this request's own logging, not before -- resetting
            # first would leave the "completed"/"failed" line uncorrelated.
            _request_id.reset(token)


def _elapsed_ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)
