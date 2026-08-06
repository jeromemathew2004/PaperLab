"""The literature review endpoint and the job result it eventually carries.

Two things are worth pinning. First that the request is *queued* rather than
served — a review runs a retrieval agent per paper and would time out any
reasonable HTTP client. Second that its output comes back through the same
``GET /v1/jobs/{id}`` an upload uses, because a generic job entity is only worth
having if a client really does write one polling loop.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from core.db import models
from core.jobs import JOB_RESULT_SCHEMA_VERSION, JobRecord, JobResult
from tests.unit.api.conftest import Harness

TOPIC = "how transformers handle long-range dependencies"


def review_payload() -> dict[str, object]:
    return {
        "topic": TOPIC,
        "summary": "Both papers use attention [1].",
        "common_findings": ["Attention beats recurrence [1][2]."],
        "contradictions": [],
        "methodology_comparison": "One pre-trains, the other translates [2].",
        "partial": False,
        "papers": [{"checksum": "a" * 64, "title": "Attention Is All You Need"}],
        "citations": [{"marker": 1, "page_number": 3, "text": "a passage"}],
        "critique": {"supported": True, "unsupported_claims": [], "invented_markers": []},
    }


class TestRequestingAReview:
    def test_is_accepted_and_queued(self, harness: Harness) -> None:
        response = harness.client.post("/v1/literature-review", json={"topic": TOPIC})

        assert response.status_code == 202
        assert response.json()["status"] == "queued"
        assert response.json()["type"] == "literature_review"

    def test_queues_the_review_task_with_the_topic(self, harness: Harness) -> None:
        harness.client.post("/v1/literature-review", json={"topic": TOPIC})

        job_type, function_path, args = harness.jobs.enqueued[0]
        assert job_type is models.JobType.LITERATURE_REVIEW
        assert function_path == "core.tasks.run_literature_review"
        assert args[0] == TOPIC

    def test_forwards_the_paper_limit(self, harness: Harness) -> None:
        harness.client.post("/v1/literature-review", json={"topic": TOPIC, "max_papers": 3})

        _, _, args = harness.jobs.enqueued[0]
        assert args[1] == 3

    def test_records_what_it_was_asked_for(self, harness: Harness) -> None:
        """So a client polling a queue of jobs can tell them apart."""
        response = harness.client.post("/v1/literature-review", json={"topic": TOPIC})

        assert response.json()["detail"]["topic"] == TOPIC

    def test_the_job_is_immediately_pollable(self, harness: Harness) -> None:
        """A client that requests and polls at once must not get a 404."""
        job_id = harness.client.post("/v1/literature-review", json={"topic": TOPIC}).json()["id"]

        assert harness.client.get(f"/v1/jobs/{job_id}").status_code == 200


class TestValidation:
    @pytest.mark.parametrize("topic", ["", "   "])
    def test_an_empty_topic_costs_no_job(self, harness: Harness, topic: str) -> None:
        response = harness.client.post("/v1/literature-review", json={"topic": topic})

        assert response.status_code in (400, 422)
        assert harness.jobs.enqueued == []

    def test_an_absurd_paper_count_is_refused(self, harness: Harness) -> None:
        """Every paper costs an agent and a share of one synthesis prompt, so an
        unbounded request exhausts a worker and a context window together."""
        response = harness.client.post(
            "/v1/literature-review", json={"topic": TOPIC, "max_papers": 500}
        )

        assert response.status_code == 422
        assert harness.jobs.enqueued == []

    def test_an_unknown_field_is_refused(self, harness: Harness) -> None:
        response = harness.client.post(
            "/v1/literature-review", json={"topic": TOPIC, "max_paper": 3}
        )

        assert response.status_code == 422

    def test_requires_a_key(self, harness: Harness) -> None:
        harness.client.headers.pop("X-API-Key")

        assert (
            harness.client.post("/v1/literature-review", json={"topic": TOPIC}).status_code == 401
        )


class TestReadingTheResultBack:
    def finished(self, harness: Harness) -> JobRecord:
        job = JobRecord(
            id=uuid.uuid4(),
            type=models.JobType.LITERATURE_REVIEW,
            status=models.JobStatus.SUCCEEDED,
            result_ref=None,
            error=None,
            detail={"topic": TOPIC},
            created_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
            result=JobResult(
                type="literature_review",
                payload=review_payload(),
                metadata={"papers": "2", "prompt": "literature_review@1"},
            ),
        )
        harness.jobs.jobs[job.id] = job
        return job

    def test_the_review_arrives_on_the_job(self, harness: Harness) -> None:
        """The same endpoint an upload is polled through -- one contract."""
        job = self.finished(harness)

        body = harness.client.get(f"/v1/jobs/{job.id}").json()

        assert body["status"] == "succeeded"
        assert body["result"]["payload"]["summary"] == "Both papers use attention [1]."

    def test_the_envelope_is_self_describing(self, harness: Harness) -> None:
        """A stored document must be readable without the code that wrote it."""
        job = self.finished(harness)

        result = harness.client.get(f"/v1/jobs/{job.id}").json()["result"]

        assert result["schema_version"] == JOB_RESULT_SCHEMA_VERSION
        assert result["type"] == "literature_review"
        assert set(result) == {"schema_version", "type", "payload", "metadata"}

    def test_every_section_survives_the_round_trip(self, harness: Harness) -> None:
        job = self.finished(harness)

        payload = harness.client.get(f"/v1/jobs/{job.id}").json()["result"]["payload"]

        assert payload["common_findings"] == ["Attention beats recurrence [1][2]."]
        assert payload["contradictions"] == []
        assert payload["citations"][0]["page_number"] == 3
        assert payload["critique"]["supported"] is True

    def test_a_document_job_uses_result_not_result_ref(self, harness: Harness) -> None:
        """result_ref points at an entity; a review is not one."""
        job = self.finished(harness)

        body = harness.client.get(f"/v1/jobs/{job.id}").json()

        assert body["result_ref"] is None
        assert body["result"] is not None

    def test_a_queued_review_has_no_result_yet(self, harness: Harness) -> None:
        response = harness.client.post("/v1/literature-review", json={"topic": TOPIC})

        assert response.json()["result"] is None
