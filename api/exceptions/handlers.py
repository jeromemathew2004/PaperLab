"""One error shape for every failure, whatever raised it.

``system_design_document.md`` §7 fixes the envelope::

    {"error": {"code": str, "message": str, "details": object|null}}

and the point of fixing it is that a client writes *one* error path. FastAPI's
own defaults do not produce that shape -- ``HTTPException`` yields ``{"detail":
...}`` and a request-validation failure yields a list -- so the handlers here
translate both, along with the domain exceptions the core raises.

**``code`` is a stable machine string; ``message`` is for a person.** Clients
branch on the code, so it must not change when the wording improves. The two
being separate is what lets the wording improve at all.

**Unhandled exceptions become a bare 500.** No message, no traceback: an
internal failure's text frequently contains a connection string, a file path, or
a fragment of a document, and none of that is the caller's. The detail belongs
in the logs, which is where the handler puts it.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from core.llm.base import LLMUnavailableError
from core.parser.exceptions import ParserError
from core.registry import RegistryError

__all__ = [
    "ApiError",
    "NotFoundError",
    "UnavailableError",
    "ValidationFailedError",
    "error_response",
    "register_exception_handlers",
]

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """A failure with an HTTP status and a stable code already decided.

    Raised by routers and services when the right response is known at the point
    of failure. Everything else -- a parser rejecting a PDF, a provider being
    unreachable -- is translated by a handler instead, so the core stays free of
    HTTP vocabulary.
    """

    status_code = status.HTTP_400_BAD_REQUEST
    code = "bad_request"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(ApiError):
    """The addressed resource does not exist."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class ValidationFailedError(ApiError):
    """The request was understood and refused: an oversized or unreadable upload."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "validation_failed"


class UnavailableError(ApiError):
    """A backend the request needs -- the model server, Redis -- cannot serve it.

    503 rather than 500 because it is not a bug in the request or in this
    process, and the message names the operator-facing fix (start the daemon,
    pull the model) that the provider already produced.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "service_unavailable"


def error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    details: object | None = None,
) -> JSONResponse:
    """Build the standard envelope."""
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details}},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach every handler to ``app``.

    Registered in one function rather than by decorator at import time so the
    app factory stays the single place that decides what an app is made of, and
    so a test can build an app without them if it ever needs the raw exception.
    """

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, error: ApiError) -> JSONResponse:
        return error_response(error.status_code, error.code, error.message, details=error.details)

    @app.exception_handler(ParserError)
    async def _parser_error(_request: Request, error: ParserError) -> JSONResponse:
        # The parser's messages are written for the person who uploaded the
        # file ("encrypted", "no extractable text"), so they are safe and useful
        # to return verbatim.
        return error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_document",
            str(error),
            details={"reason": type(error).__name__},
        )

    @app.exception_handler(LLMUnavailableError)
    async def _llm_unavailable(_request: Request, error: LLMUnavailableError) -> JSONResponse:
        return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, "llm_unavailable", str(error))

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    async def _database_unavailable(request: Request, error: Exception) -> JSONResponse:
        # These two are SQLAlchemy's connection-level failures: refused, dropped,
        # authentication rejected, database gone. They are not bugs in this
        # process, so 503 rather than 500 -- the same reasoning as an unreachable
        # model server. The driver's message is *not* returned: it contains the
        # host, the port and the user it tried.
        logger.exception("Database unavailable serving %s %s", request.method, request.url.path)
        return error_response(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "database_unavailable",
            "The database is not reachable. Check the service and DATABASE_URL.",
        )

    @app.exception_handler(RegistryError)
    async def _registry_error(_request: Request, error: RegistryError) -> JSONResponse:
        # A configuration mistake, and the message already lists the valid
        # options -- which is exactly what the caller needs to fix it.
        return error_response(status.HTTP_400_BAD_REQUEST, "invalid_configuration", str(error))

    @app.exception_handler(ValueError)
    async def _value_error(_request: Request, error: ValueError) -> JSONResponse:
        # The core raises ValueError for caller mistakes it can state plainly
        # ("Cannot answer an empty question"), and only for those.
        return error_response(status.HTTP_400_BAD_REQUEST, "bad_request", str(error))

    @app.exception_handler(RequestValidationError)
    async def _request_validation(_request: Request, error: RequestValidationError) -> JSONResponse:
        return error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_failed",
            "The request body or parameters did not validate.",
            details={"errors": _serializable_errors(error)},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception(_request: Request, error: StarletteHTTPException) -> JSONResponse:
        return error_response(
            error.status_code,
            _CODES_BY_STATUS.get(error.status_code, "http_error"),
            str(error.detail),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, error: Exception) -> JSONResponse:
        logger.exception("Unhandled error serving %s %s", request.method, request.url.path)
        return error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            "The server failed to handle the request.",
        )


_CODES_BY_STATUS = {
    status.HTTP_401_UNAUTHORIZED: "unauthorized",
    status.HTTP_403_FORBIDDEN: "forbidden",
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
    status.HTTP_413_CONTENT_TOO_LARGE: "payload_too_large",
    status.HTTP_429_TOO_MANY_REQUESTS: "rate_limited",
}
"""Stable codes for the statuses Starlette raises on its own behalf."""


def _serializable_errors(error: RequestValidationError) -> list[dict[str, Any]]:
    """Strip a validation report down to what will survive JSON encoding.

    Pydantic attaches the offending input to each error, and for a file upload
    that input is bytes -- which the default encoder cannot serialise, turning a
    422 into a 500.
    """
    return [
        {"loc": [str(part) for part in item.get("loc", ())], "msg": str(item.get("msg", ""))}
        for item in error.errors()
    ]
