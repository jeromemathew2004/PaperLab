"""Structured request logging: the correlation id and the JSON it produces.

The middleware's own "request failed" branch is tested against a bare
Starlette app rather than the full harness: this project's own catch-all
exception handler (``api/exceptions/handlers.py``) turns every unhandled
error into a response *before* it would ever re-reach this middleware as a
raised exception, so that branch cannot fire through the real app at all --
only through something built without that handler, exactly like this test.
"""

from __future__ import annotations

import json
import logging

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from api.logging_config import _JsonFormatter, configure_logging
from api.middleware.request_logging import (
    REQUEST_ID_HEADER,
    RequestIdFilter,
    RequestLoggingMiddleware,
    _request_id,
    current_request_id,
)
from tests.unit.api.conftest import Harness


class TestMiddleware:
    def test_a_response_carries_a_request_id(self, harness: Harness) -> None:
        response = harness.client.get("/v1/health")

        assert response.headers[REQUEST_ID_HEADER]

    def test_an_incoming_request_id_is_preserved(self, harness: Harness) -> None:
        response = harness.client.get("/v1/health", headers={REQUEST_ID_HEADER: "caller-supplied"})

        assert response.headers[REQUEST_ID_HEADER] == "caller-supplied"

    def test_each_request_gets_a_different_id_by_default(self, harness: Harness) -> None:
        first = harness.client.get("/v1/health").headers[REQUEST_ID_HEADER]
        second = harness.client.get("/v1/health").headers[REQUEST_ID_HEADER]

        assert first != second

    def test_no_request_id_is_active_outside_a_request(self) -> None:
        assert current_request_id() is None


class TestMiddlewareFailurePath:
    """Against a bare Starlette app -- see the module docstring for why."""

    @pytest.fixture
    def failing_app(self) -> Starlette:
        async def boom(_request: object) -> None:
            raise RuntimeError("boom")

        app = Starlette(routes=[Route("/boom", boom)])
        app.add_middleware(RequestLoggingMiddleware)
        return app

    def test_the_exception_still_propagates(self, failing_app: Starlette) -> None:
        client = TestClient(failing_app, raise_server_exceptions=True)

        with pytest.raises(RuntimeError, match="boom"):
            client.get("/boom")

    def test_it_is_logged_before_re_raising(
        self, failing_app: Starlette, caplog: pytest.LogCaptureFixture
    ) -> None:
        client = TestClient(failing_app, raise_server_exceptions=False)

        with caplog.at_level(logging.INFO, logger="api.middleware.request_logging"):
            client.get("/boom")

        assert any(record.message == "request failed" for record in caplog.records)

    def test_the_context_var_is_reset_even_on_failure(self, failing_app: Starlette) -> None:
        client = TestClient(failing_app, raise_server_exceptions=False)

        client.get("/boom")

        assert current_request_id() is None


class TestRequestIdFilter:
    def test_injects_the_active_request_id(self) -> None:
        token = _request_id.set("abc-123")
        try:
            record = logging.LogRecord("test", logging.INFO, "", 0, "hi", (), None)
            RequestIdFilter().filter(record)
        finally:
            _request_id.reset(token)

        assert record.request_id == "abc-123"  # type: ignore[attr-defined]

    def test_defaults_to_a_dash_with_no_active_request(self) -> None:
        record = logging.LogRecord("test", logging.INFO, "", 0, "hi", (), None)

        RequestIdFilter().filter(record)

        assert record.request_id == "-"  # type: ignore[attr-defined]


class TestJsonFormatter:
    def _record(self, **extra: object) -> logging.LogRecord:
        record = logging.LogRecord("api.test", logging.INFO, "", 0, "hello", (), None)
        for key, value in extra.items():
            setattr(record, key, value)
        return record

    def test_produces_valid_json_with_the_stable_keys(self) -> None:
        payload = json.loads(_JsonFormatter().format(self._record(request_id="req-1")))

        assert payload["level"] == "INFO"
        assert payload["logger"] == "api.test"
        assert payload["message"] == "hello"
        assert payload["request_id"] == "req-1"
        assert "timestamp" in payload

    def test_defaults_request_id_to_a_dash_when_absent(self) -> None:
        payload = json.loads(_JsonFormatter().format(self._record()))

        assert payload["request_id"] == "-"

    def test_extra_fields_pass_through_verbatim(self) -> None:
        payload = json.loads(
            _JsonFormatter().format(self._record(http_method="GET", duration_ms=12.5))
        )

        assert payload["http_method"] == "GET"
        assert payload["duration_ms"] == 12.5

    def test_exception_info_is_included(self) -> None:
        try:
            raise ValueError("broke")
        except ValueError:
            import sys

            record = logging.LogRecord(
                "api.test", logging.ERROR, "", 0, "failed", (), sys.exc_info()
            )

        payload = json.loads(_JsonFormatter().format(record))

        assert "ValueError: broke" in payload["exception"]


class TestConfigureLogging:
    def test_is_idempotent(self) -> None:
        configure_logging()
        configure_logging()

        assert len(logging.getLogger().handlers) == 1

    def test_sets_the_requested_level(self) -> None:
        configure_logging("DEBUG")

        assert logging.getLogger().level == logging.DEBUG

        configure_logging("INFO")  # restore, so later tests see the normal default
