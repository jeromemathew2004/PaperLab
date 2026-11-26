"""The comparison endpoint and the job result it eventually carries.

Mostly the same contract as the literature review — queued, not served, and read
back through the same ``GET /v1/jobs/{id}``. What is worth pinning separately is
the validation the *schema alone cannot express*: ``min_length`` counts a list,
so naming one paper twice satisfies it while describing a comparison of a paper
with itself. That check has to happen before a job is created, or a request that
can never succeed costs a worker a full run first.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from core.db import models
from core.jobs import JobRecord, JobResult
from tests.unit.api.conftest import Harness

FIRST = str(uuid.uuid4())
SECOND = str(uuid.uuid4())


def comparison_payload() -> dict[str, object]:
    return {
        "focus": "methods, results, and conclusions",
        "overview": "Both papers model sequences [1].",
        "methods": "One uses attention [1], the other recurrence [2].",
        "results": "28.4 BLEU [1] against 26.1 [2].",
        "conclusions": "Both claim state of the art [1][2].",
        "agreements": ["Attention helps [1][2]."],
        "disagreements": [],
        "partial": False,
        "papers": [{"checksum": "a" * 64, "title": "Attention Is All You Need"}],
        "citations": [{"marker": 1, "page_number": 3, "text": "a passage"}],
        "critique": {"supported": True, "unsupported_claims": [], "invented_markers": []},
    }


class TestRequestingAComparison:
    def test_is_accepted_and_queued(self, harness: Harness) -> None:
        response = harness.client.post("/v1/compare", json={"paper_ids": [FIRST, SECOND]})

        assert response.status_code == 202
        assert response.json()["status"] == "queued"
        assert response.json()["type"] == "comparison"

    def test_queues_the_compare_task_with_the_papers(self, harness: Harness) -> None:
        harness.client.post("/v1/compare", json={"paper_ids": [FIRST, SECOND]})

        job_type, function_path, args = harness.jobs.enqueued[0]
        assert job_type is models.JobType.COMPARISON
        assert function_path == "core.tasks.run_paper_comparison"
        assert args[0] == [FIRST, SECOND]

    def test_forwards_the_focus(self, harness: Harness) -> None:
        harness.client.post(
            "/v1/compare", json={"paper_ids": [FIRST, SECOND], "focus": "training data"}
        )

        _, _, args = harness.jobs.enqueued[0]
        assert args[1] == "training data"

    def test_an_absent_focus_is_left_to_the_crew(self, harness: Harness) -> None:
        """So the product default lives in one place rather than being restated
        by every caller."""
        harness.client.post("/v1/compare", json={"paper_ids": [FIRST, SECOND]})

        _, _, args = harness.jobs.enqueued[0]
        assert args[1] is None

    def test_records_what_it_was_asked_for(self, harness: Harness) -> None:
        response = harness.client.post("/v1/compare", json={"paper_ids": [FIRST, SECOND]})

        assert FIRST in response.json()["detail"]["papers"]

    def test_the_job_is_immediately_pollable(self, harness: Harness) -> None:
        job_id = harness.client.post("/v1/compare", json={"paper_ids": [FIRST, SECOND]}).json()[
            "id"
        ]

        assert harness.client.get(f"/v1/jobs/{job_id}").status_code == 200

    def test_repeated_ids_are_collapsed_before_queueing(self, harness: Harness) -> None:
        """A duplicate would otherwise take a share of the passage budget from a
        paper genuinely being compared."""
        third = str(uuid.uuid4())
        harness.client.post("/v1/compare", json={"paper_ids": [FIRST, SECOND, FIRST, third]})

        _, _, args = harness.jobs.enqueued[0]
        assert args[0] == [FIRST, SECOND, third]


class TestValidation:
    def test_one_paper_is_refused(self, harness: Harness) -> None:
        response = harness.client.post("/v1/compare", json={"paper_ids": [FIRST]})

        assert response.status_code == 422
        assert harness.jobs.enqueued == []

    def test_the_same_paper_twice_costs_no_job(self, harness: Harness) -> None:
        """The check the schema cannot make: two entries, one paper."""
        response = harness.client.post("/v1/compare", json={"paper_ids": [FIRST, FIRST]})

        assert response.status_code in (400, 422)
        assert harness.jobs.enqueued == []

    @pytest.mark.parametrize("focus", ["   ", "\t"])
    def test_a_blank_focus_costs_no_job(self, harness: Harness, focus: str) -> None:
        response = harness.client.post(
            "/v1/compare", json={"paper_ids": [FIRST, SECOND], "focus": focus}
        )

        assert response.status_code in (400, 422)
        assert harness.jobs.enqueued == []

    def test_an_absurd_paper_count_is_refused(self, harness: Harness) -> None:
        """Every paper's passages share one synthesis prompt."""
        response = harness.client.post(
            "/v1/compare", json={"paper_ids": [str(uuid.uuid4()) for _ in range(50)]}
        )

        assert response.status_code == 422
        assert harness.jobs.enqueued == []

    def test_a_malformed_id_is_refused(self, harness: Harness) -> None:
        response = harness.client.post("/v1/compare", json={"paper_ids": [FIRST, "not-a-uuid"]})

        assert response.status_code == 422

    def test_an_unknown_field_is_refused(self, harness: Harness) -> None:
        response = harness.client.post(
            "/v1/compare", json={"paper_ids": [FIRST, SECOND], "focu": "methods"}
        )

        assert response.status_code == 422

    def test_requires_a_key(self, harness: Harness) -> None:
        harness.client.headers.pop("X-API-Key")

        response = harness.client.post("/v1/compare", json={"paper_ids": [FIRST, SECOND]})
        assert response.status_code == 401


class TestReadingTheResultBack:
    def finished(self, harness: Harness) -> JobRecord:
        job = JobRecord(
            id=uuid.uuid4(),
            type=models.JobType.COMPARISON,
            status=models.JobStatus.SUCCEEDED,
            result_ref=None,
            error=None,
            detail={"papers": f"{FIRST}, {SECOND}"},
            created_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
            result=JobResult(
                type="comparison",
                payload=comparison_payload(),
                metadata={"papers": "2", "prompt": "comparison@1"},
            ),
        )
        harness.jobs.jobs[job.id] = job
        return job

    def test_the_comparison_arrives_on_the_job(self, harness: Harness) -> None:
        """The same endpoint an upload is polled through -- one contract."""
        job = self.finished(harness)

        body = harness.client.get(f"/v1/jobs/{job.id}").json()

        assert body["status"] == "succeeded"
        assert body["result"]["payload"]["methods"].startswith("One uses attention")

    def test_the_envelope_names_its_own_type(self, harness: Harness) -> None:
        """A stored document must be readable without the code that wrote it."""
        job = self.finished(harness)

        result = harness.client.get(f"/v1/jobs/{job.id}").json()["result"]

        assert result["type"] == "comparison"

    def test_a_failed_comparison_reports_why(self, harness: Harness) -> None:
        """An id naming no paper fails the job rather than being skipped, so the
        reason has to survive to the poller."""
        job = JobRecord(
            id=uuid.uuid4(),
            type=models.JobType.COMPARISON,
            status=models.JobStatus.FAILED,
            result_ref=None,
            error=f"UnknownPapersError: No indexed paper for id(s): {SECOND}.",
            detail={"papers": f"{FIRST}, {SECOND}"},
            created_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
        )
        harness.jobs.jobs[job.id] = job

        body = harness.client.get(f"/v1/jobs/{job.id}").json()

        assert body["status"] == "failed"
        assert SECOND in body["error"]
