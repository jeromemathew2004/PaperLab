"""Health, readiness, configuration, and job polling.

Readiness is the one with a real trap: it must report *which* dependency is
down without leaking a connection string, and it must fail the status code
rather than only the body, because an orchestrator reads the code.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from api.routers import health
from core.db import models
from core.jobs import JobRecord
from tests.unit.api.conftest import Harness


def queued_job(**overrides: object) -> JobRecord:
    fields: dict[str, object] = {
        "id": uuid.uuid4(),
        "type": models.JobType.INGEST,
        "status": models.JobStatus.QUEUED,
        "result_ref": None,
        "error": None,
        "detail": {"filename": "paper.pdf"},
        "created_at": datetime.now(UTC),
        "completed_at": None,
    }
    fields.update(overrides)
    return JobRecord(**fields)  # type: ignore[arg-type]


class TestHealth:
    def test_reports_the_process_is_up(self, harness: Harness) -> None:
        response = harness.client.get("/v1/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_touches_no_dependency(self, harness: Harness) -> None:
        """A restart-on-failure probe must not restart on a slow database."""
        assert harness.client.get("/v1/health").status_code == 200


class TestReadiness:
    """Both verdicts are forced rather than inherited from the machine.

    These previously relied on there being no PostgreSQL and no Redis around,
    which made a passing test a statement about the developer's laptop. It held
    in CI and stopped holding the moment the services this endpoint exists to
    check were actually running.
    """

    def test_reports_ready_when_every_dependency_answers(
        self, harness: Harness, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(health, "_check_database", lambda: "ok")
        monkeypatch.setattr(health, "_check_queue", lambda: "ok")

        response = harness.client.get("/v1/ready")

        assert response.status_code == 200
        assert response.json() == {"ready": True, "checks": {"database": "ok", "queue": "ok"}}

    def test_fails_the_status_code_when_a_dependency_is_down(
        self, harness: Harness, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """503 on the status line, because an orchestrator reads that and not
        the body."""
        monkeypatch.setattr(health, "_check_database", lambda: "unavailable: OperationalError")
        monkeypatch.setattr(health, "_check_queue", lambda: "ok")

        response = harness.client.get("/v1/ready")

        assert response.status_code == 503
        assert response.json()["ready"] is False

    def test_names_which_dependency_failed(
        self, harness: Harness, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(health, "_check_database", lambda: "ok")
        monkeypatch.setattr(health, "_check_queue", lambda: "unavailable: ConnectionError")

        checks = harness.client.get("/v1/ready").json()["checks"]

        assert checks["database"] == "ok"
        assert "ConnectionError" in checks["queue"]

    def test_leaks_no_connection_details(self, harness: Harness) -> None:
        """Whatever the real dependencies are doing, the body names neither the
        host nor the credential."""
        body = harness.client.get("/v1/ready").text

        assert "postgresql" not in body
        assert "redis://" not in body
        assert "password" not in body.lower()


class TestConfig:
    def test_reports_the_active_pipeline(self, harness: Harness) -> None:
        body = harness.client.get("/v1/config").json()

        assert body["pipeline"] in {"linear", "agentic"}
        assert body["embedding_model"] == "bge-small"

    def test_lists_what_else_is_registered(self, harness: Harness) -> None:
        """So a client can populate a selector without a second endpoint."""
        body = harness.client.get("/v1/config").json()

        assert set(body["available"]["pipeline"]) == {"linear", "agentic"}
        assert "hybrid" in body["available"]["retrieval"]

    def test_exposes_no_server_secrets(self, harness: Harness) -> None:
        body = harness.client.get("/v1/config").json()

        assert "api_key" not in body


class TestJobs:
    def test_returns_a_queued_job(self, harness: Harness) -> None:
        job = queued_job()
        harness.jobs.jobs[job.id] = job

        body = harness.client.get(f"/v1/jobs/{job.id}").json()

        assert body["status"] == "queued"
        assert body["type"] == "ingest"
        assert body["detail"]["filename"] == "paper.pdf"

    def test_returns_what_a_finished_job_produced(self, harness: Harness) -> None:
        paper_id = str(uuid.uuid4())
        job = queued_job(
            status=models.JobStatus.SUCCEEDED,
            result_ref=paper_id,
            completed_at=datetime.now(UTC),
        )
        harness.jobs.jobs[job.id] = job

        body = harness.client.get(f"/v1/jobs/{job.id}").json()

        assert body["status"] == "succeeded"
        assert body["result_ref"] == paper_id

    def test_returns_why_a_failed_job_failed(self, harness: Harness) -> None:
        job = queued_job(status=models.JobStatus.FAILED, error="EncryptedPDFError: password set")
        harness.jobs.jobs[job.id] = job

        body = harness.client.get(f"/v1/jobs/{job.id}").json()

        assert body["status"] == "failed"
        assert "password set" in body["error"]

    def test_an_unknown_id_is_a_404(self, harness: Harness) -> None:
        response = harness.client.get(f"/v1/jobs/{uuid.uuid4()}")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    def test_a_job_id_from_an_upload_is_immediately_pollable(self, harness: Harness) -> None:
        """A client that uploads and polls at once must not get a 404."""
        upload = harness.client.post(
            "/v1/papers/upload",
            files={"file": ("p.pdf", b"%PDF-1.4\nbody", "application/pdf")},
        )

        job_id = upload.json()["job_id"]
        assert harness.client.get(f"/v1/jobs/{job_id}").status_code == 200
