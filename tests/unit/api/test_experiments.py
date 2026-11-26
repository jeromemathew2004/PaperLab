"""The experiments endpoints: running one, and reading what was run and how it scored.

``POST /v1/experiments/run`` is queued, not served -- the same contract
``test_compare.py`` pins for comparisons, just with a different task. The
three GET routes are stubbed against an in-memory fake, so these are about the
HTTP contract (404s, response shape) rather than persistence, which the
``postgres``-marked integration tests already cover.
"""

from __future__ import annotations

import uuid

from core.db import models
from tests.unit.api.conftest import Harness


class TestRunningAnExperiment:
    def test_is_accepted_and_queued(self, harness: Harness) -> None:
        response = harness.client.post("/v1/experiments/run", json={"retriever": "hybrid"})

        assert response.status_code == 202
        assert response.json()["status"] == "queued"
        assert response.json()["type"] == "experiment"

    def test_queues_the_experiment_task_with_the_config(self, harness: Harness) -> None:
        harness.client.post("/v1/experiments/run", json={"retriever": "hybrid"})

        job_type, function_path, args = harness.jobs.enqueued[0]
        assert job_type is models.JobType.EXPERIMENT
        assert function_path == "core.tasks.run_experiment"
        assert args[0] == {"retriever": "hybrid", "reranker": None}

    def test_forwards_the_dataset_and_k(self, harness: Harness) -> None:
        harness.client.post(
            "/v1/experiments/run",
            json={"retriever": "dense", "dataset": "benchmarks/retrieval/v2.json", "k": 5},
        )

        _, _, args = harness.jobs.enqueued[0]
        assert args[1] == "benchmarks/retrieval/v2.json"
        assert args[2] == 5

    def test_forwards_repeats(self, harness: Harness) -> None:
        harness.client.post("/v1/experiments/run", json={"retriever": "dense", "repeats": 5})

        _, _, args = harness.jobs.enqueued[0]
        assert args[3] == 5

    def test_repeats_defaults_to_three(self, harness: Harness) -> None:
        harness.client.post("/v1/experiments/run", json={"retriever": "dense"})

        _, _, args = harness.jobs.enqueued[0]
        assert args[3] == 3

    def test_an_unset_pipeline_is_not_recorded_in_the_config(self, harness: Harness) -> None:
        """Preserves the retrieval-only config shape exactly, so a pre-existing
        experiment's recorded config is unaffected by this field existing."""
        harness.client.post("/v1/experiments/run", json={"retriever": "hybrid"})

        _, _, args = harness.jobs.enqueued[0]
        assert args[0] == {"retriever": "hybrid", "reranker": None}

    def test_a_set_pipeline_is_recorded_in_the_config(self, harness: Harness) -> None:
        harness.client.post(
            "/v1/experiments/run", json={"retriever": "hybrid", "pipeline": "agentic"}
        )

        _, _, args = harness.jobs.enqueued[0]
        assert args[0] == {"retriever": "hybrid", "reranker": None, "pipeline": "agentic"}

    def test_an_unknown_field_is_refused(self, harness: Harness) -> None:
        response = harness.client.post(
            "/v1/experiments/run", json={"retriever": "hybrid", "retreiver": "typo"}
        )

        assert response.status_code == 422

    def test_a_missing_retriever_is_a_422(self, harness: Harness) -> None:
        assert harness.client.post("/v1/experiments/run", json={}).status_code == 422


class TestListingExperiments:
    def test_an_empty_corpus_returns_nothing(self, harness: Harness) -> None:
        body = harness.client.get("/v1/experiments").json()

        assert body["items"] == []
        assert body["total"] == 0

    def test_lists_a_created_experiment(self, harness: Harness) -> None:
        harness.uow.experiments.create(
            pipeline_config={"retriever": "hybrid"}, dataset_ref="a.json"
        )

        body = harness.client.get("/v1/experiments").json()

        assert body["total"] == 1
        assert body["items"][0]["pipeline_config"] == {"retriever": "hybrid"}
        assert body["items"][0]["dataset_ref"] == "a.json"


class TestGettingOneExperiment:
    def test_returns_what_was_run(self, harness: Harness) -> None:
        experiment = harness.uow.experiments.create(
            pipeline_config={"retriever": "hybrid", "reranker": None}, dataset_ref="a.json"
        )

        body = harness.client.get(f"/v1/experiments/{experiment.id}").json()

        assert body["id"] == str(experiment.id)
        assert body["pipeline_config"] == {"retriever": "hybrid", "reranker": None}

    def test_an_unknown_id_is_a_404(self, harness: Harness) -> None:
        response = harness.client.get(f"/v1/experiments/{uuid.uuid4()}")

        assert response.status_code == 404


class TestGettingAnEvaluation:
    def test_returns_the_metrics(self, harness: Harness) -> None:
        experiment = harness.uow.experiments.create(
            pipeline_config={"retriever": "hybrid"}, dataset_ref="a.json"
        )
        harness.uow.experiments.record_evaluation(
            experiment.id, metrics={"recall_at_10": 0.8, "mrr": 0.9}
        )

        body = harness.client.get(f"/v1/experiments/{experiment.id}/evaluation").json()

        assert body["experiment_id"] == str(experiment.id)
        assert body["metrics"] == {"recall_at_10": 0.8, "mrr": 0.9}

    def test_returns_observations_alongside_scalar_metrics(self, harness: Harness) -> None:
        """A generation experiment's metrics mix floats (means) with lists
        (per-repeat observations) -- both must round-trip through the API."""
        experiment = harness.uow.experiments.create(
            pipeline_config={"pipeline": "linear"}, dataset_ref="a.json"
        )
        harness.uow.experiments.record_evaluation(
            experiment.id,
            metrics={
                "faithfulness_mean": 0.9,
                "faithfulness_observations": [0.8, 1.0, 0.9],
            },
        )

        body = harness.client.get(f"/v1/experiments/{experiment.id}/evaluation").json()

        assert body["metrics"]["faithfulness_mean"] == 0.9
        assert body["metrics"]["faithfulness_observations"] == [0.8, 1.0, 0.9]

    def test_an_unknown_experiment_is_a_404(self, harness: Harness) -> None:
        response = harness.client.get(f"/v1/experiments/{uuid.uuid4()}/evaluation")

        assert response.status_code == 404

    def test_an_unevaluated_experiment_is_a_404_not_an_empty_body(self, harness: Harness) -> None:
        """The experiment exists but scoring has not landed yet -- a caller
        polling too early gets a clear 404, not a body that looks like a
        zero-everything score."""
        experiment = harness.uow.experiments.create(
            pipeline_config={"retriever": "dense"}, dataset_ref="a.json"
        )

        response = harness.client.get(f"/v1/experiments/{experiment.id}/evaluation")

        assert response.status_code == 404
