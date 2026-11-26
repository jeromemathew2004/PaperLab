"""Authentication, rate limiting, and the error envelope.

These are the tests that would let a real security defect ship: an endpoint
reachable without a key, a limiter that counts the wrong thing, an error
response whose shape a client cannot parse. They assert on the *contract* rather
than the implementation, so replacing the fixed-window limiter with a Redis one
should leave them all passing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from api.middleware.rate_limit import RateLimitMiddleware
from tests.unit.api.conftest import API_KEY, Harness, build_harness, make_settings


class TestApiKey:
    def test_a_protected_route_needs_a_key(self, harness: Harness) -> None:
        harness.client.headers.pop("X-API-Key")

        response = harness.client.get("/v1/papers")

        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthorized"

    def test_a_wrong_key_is_rejected(self, harness: Harness) -> None:
        harness.client.headers["X-API-Key"] = "not-the-key"

        assert harness.client.get("/v1/papers").status_code == 401

    def test_the_right_key_is_accepted(self, harness: Harness) -> None:
        assert harness.client.get("/v1/papers").status_code == 200

    @pytest.mark.parametrize("path", ["/v1/health", "/v1/ready", "/docs", "/openapi.json"])
    def test_probes_and_docs_are_exempt(self, harness: Harness, path: str) -> None:
        """A probe that needs a secret fails during the incident it exists to detect."""
        harness.client.headers.pop("X-API-Key")

        assert harness.client.get(path).status_code != 401

    def test_a_trailing_slash_does_not_bypass_the_check(self, harness: Harness) -> None:
        harness.client.headers.pop("X-API-Key")

        response = harness.client.get("/v1/papers/", follow_redirects=True)

        assert response.status_code == 401

    def test_no_configured_key_leaves_every_route_open(self, tmp_path: Path) -> None:
        """The documented behaviour that keeps an untouched checkout runnable."""
        with build_harness(make_settings(tmp_path, api_key=None)) as open_app:
            open_app.client.headers.pop("X-API-Key")

            assert open_app.client.get("/v1/health").status_code == 200
            assert open_app.client.get("/v1/papers").status_code == 200


class TestRateLimit:
    def test_llm_routes_are_limited(self, tmp_path: Path) -> None:
        with build_harness(make_settings(tmp_path, rate_limit_per_minute=2)) as limited:
            body = {"question": "How?"}
            statuses = [limited.client.post("/v1/query", json=body).status_code for _ in range(3)]

        assert statuses == [200, 200, 429]

    def test_a_limited_response_says_when_to_retry(self, tmp_path: Path) -> None:
        """A client without Retry-After guesses, and guessing clients retry at once."""
        with build_harness(make_settings(tmp_path, rate_limit_per_minute=1)) as capped:
            capped.client.post("/v1/query", json={"question": "How?"})
            refused = capped.client.post("/v1/query", json={"question": "How?"})

        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "rate_limited"
        assert int(refused.headers["Retry-After"]) >= 1

    def test_browsing_is_not_limited(self, tmp_path: Path) -> None:
        """Listing costs a database round trip; a query costs a model call."""
        with build_harness(make_settings(tmp_path, rate_limit_per_minute=1)) as capped:
            statuses = [capped.client.get("/v1/papers").status_code for _ in range(4)]

        assert statuses == [200, 200, 200, 200]

    def test_callers_are_counted_separately(self, tmp_path: Path) -> None:
        with build_harness(
            make_settings(tmp_path, api_key=None, rate_limit_per_minute=1)
        ) as capped:
            capped.client.headers.pop("X-API-Key")
            first = capped.client.post(
                "/v1/query", json={"question": "How?"}, headers={"X-API-Key": "one"}
            )
            second = capped.client.post(
                "/v1/query", json={"question": "How?"}, headers={"X-API-Key": "two"}
            )

        assert first.status_code == 200
        assert second.status_code == 200

    def test_a_limit_below_one_is_a_misconfiguration(self) -> None:
        with pytest.raises(ValueError, match="at least 1"):
            RateLimitMiddleware(lambda *_: None, limit=0)  # type: ignore[arg-type]


class TestErrorEnvelope:
    def test_a_missing_resource_uses_the_standard_shape(self, harness: Harness) -> None:
        import uuid

        response = harness.client.get(f"/v1/papers/{uuid.uuid4()}")

        assert response.status_code == 404
        assert set(response.json()["error"]) == {"code", "message", "details"}

    def test_a_malformed_body_uses_the_standard_shape(self, harness: Harness) -> None:
        """FastAPI's own default is a bare list, which a client cannot branch on."""
        response = harness.client.post("/v1/query", json={"not_a_question": 1})

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_failed"

    def test_an_unknown_route_uses_the_standard_shape(self, harness: Harness) -> None:
        response = harness.client.get("/v1/nothing-here")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    def test_an_unreachable_database_is_a_503_not_a_500(self, harness: Harness) -> None:
        """It is not a bug in this process, and a 500 tells an operator nothing."""
        from sqlalchemy.exc import OperationalError

        from api.dependencies import get_unit_of_work

        def failing() -> object:
            raise OperationalError("SELECT 1", {}, Exception("password authentication failed"))

        harness.app.dependency_overrides[get_unit_of_work] = lambda: failing

        response = harness.client.get("/v1/papers")

        assert response.status_code == 503
        assert response.json()["error"]["code"] == "database_unavailable"

    def test_a_database_failure_leaks_no_connection_details(self, harness: Harness) -> None:
        from sqlalchemy.exc import OperationalError

        from api.dependencies import get_unit_of_work

        def failing() -> object:
            raise OperationalError("SELECT 1", {}, Exception("user=postgres host=10.0.0.4"))

        harness.app.dependency_overrides[get_unit_of_work] = lambda: failing

        body = harness.client.get("/v1/papers").text

        assert "10.0.0.4" not in body
        assert "postgres" not in body

    def test_the_key_is_never_echoed_back(self, harness: Harness) -> None:
        harness.client.headers["X-API-Key"] = "wrong-but-secret"

        assert "wrong-but-secret" not in harness.client.get("/v1/papers").text


class TestOpenApi:
    def test_documents_every_endpoint(self, harness: Harness) -> None:
        """The generated document is the ground truth system design §7 tracks."""
        paths = harness.client.get("/openapi.json").json()["paths"]

        assert {"/v1/health", "/v1/papers", "/v1/query", "/v1/jobs/{job_id}"} <= set(paths)

    def test_every_route_is_versioned(self, harness: Harness) -> None:
        paths = harness.client.get("/openapi.json").json()["paths"]

        assert all(path.startswith("/v1/") for path in paths)


def test_the_api_key_header_name_is_stable() -> None:
    """Clients hard-code it; changing it is a breaking change, not a rename."""
    from api.middleware.auth import API_KEY_HEADER

    assert API_KEY_HEADER == "X-API-Key"
    assert API_KEY == "test-key"
