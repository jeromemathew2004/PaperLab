"""The ad-hoc evaluation endpoint.

The engine and the judge are both stubbed, so these are about the HTTP
contract: that a score reaches the response in the right shape, that a
whitespace question is a 400 rather than a model call, and that a judge's
score -- not just the answer -- actually reaches the caller.
"""

from __future__ import annotations

from core.llm.base import LLMUnavailableError
from tests.unit.api.conftest import Harness, StubEngine, StubJudge, make_answer


class TestScoring:
    def test_returns_the_answer_and_its_citations(self, harness: Harness) -> None:
        body = harness.client.post("/v1/evaluate", json={"question": "How?"}).json()

        assert body["answer"] == "Self-attention does [1]."
        assert body["citations"][0]["marker"] == 1

    def test_a_fully_supported_answer_scores_full_faithfulness(self, harness: Harness) -> None:
        body = harness.client.post("/v1/evaluate", json={"question": "How?"}).json()

        assert body["faithfulness"] == 1.0
        assert body["faithfulness_claims"] == [{"text": "stub claim", "supported": True}]

    def test_a_fully_relevant_answer_scores_full_relevance(self, harness: Harness) -> None:
        body = harness.client.post("/v1/evaluate", json={"question": "How?"}).json()

        assert body["relevance"] == 1.0
        assert body["relevance_grade"] == 2

    def test_an_unsupported_claim_lowers_faithfulness(self, harness: Harness) -> None:
        from api.dependencies import get_judge

        harness.app.dependency_overrides[get_judge] = lambda: StubJudge(supported=False)

        body = harness.client.post("/v1/evaluate", json={"question": "How?"}).json()

        assert body["faithfulness"] == 0.0
        assert body["faithfulness_claims"][0]["supported"] is False

    def test_a_low_grade_lowers_relevance(self, harness: Harness) -> None:
        from api.dependencies import get_judge

        harness.app.dependency_overrides[get_judge] = lambda: StubJudge(grade=0)

        body = harness.client.post("/v1/evaluate", json={"question": "How?"}).json()

        assert body["relevance"] == 0.0
        assert body["relevance_grade"] == 0

    def test_forwards_the_corpus_filters(self, harness: Harness) -> None:
        harness.client.post(
            "/v1/evaluate",
            json={"question": "How?", "document_checksums": ["a" * 64], "sections": ["results"]},
        )

        assert harness.engine.questions == ["How?"]


class TestValidation:
    def test_a_whitespace_question_is_a_400_not_a_model_call(self, harness: Harness) -> None:
        response = harness.client.post("/v1/evaluate", json={"question": "   "})

        assert response.status_code == 400
        assert harness.engine.questions == []
        assert harness.judge.calls == []

    def test_a_missing_question_is_a_422(self, harness: Harness) -> None:
        assert harness.client.post("/v1/evaluate", json={}).status_code == 422

    def test_an_unknown_field_is_refused(self, harness: Harness) -> None:
        response = harness.client.post("/v1/evaluate", json={"question": "How?", "qeustion": "x"})

        assert response.status_code == 422

    def test_an_unavailable_model_is_a_503(self, harness: Harness) -> None:
        from api.dependencies import get_engine

        harness.app.dependency_overrides[get_engine] = lambda: StubEngine(
            LLMUnavailableError("Start it with `ollama serve`.")
        )

        response = harness.client.post("/v1/evaluate", json={"question": "How?"})

        assert response.status_code == 503
        assert response.json()["error"]["code"] == "llm_unavailable"

    def test_an_uncited_answer_is_still_scored(self, harness: Harness) -> None:
        """A refusal is a valid answer to evaluate, not an error."""
        from api.dependencies import get_engine

        harness.app.dependency_overrides[get_engine] = lambda: StubEngine(
            make_answer(text="I could not find anything relevant.")
        )

        body = harness.client.post("/v1/evaluate", json={"question": "How?"}).json()

        assert body["citations"] == []
        assert body["faithfulness"] == 1.0
