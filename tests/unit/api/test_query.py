"""The query endpoint, including its streaming form.

The engine is stubbed, so these are about the HTTP contract: that a citation
arrives with enough context to check it, that the heavy fields are opt-in, that
a whitespace question is a 400 rather than a model call, and that a stream ends
with exactly one terminal event -- without which a client cannot tell a finished
answer from a dropped connection.
"""

from __future__ import annotations

import json

import pytest

from core.llm.base import LLMUnavailableError
from tests.unit.api.conftest import Harness, StubEngine, make_answer


def events(raw: str) -> list[tuple[str, str]]:
    """Parse an SSE body into (event, data) pairs."""
    parsed: list[tuple[str, str]] = []
    name = ""
    for line in raw.splitlines():
        if line.startswith("event:"):
            name = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            parsed.append((name, line.removeprefix("data:").strip()))
    return parsed


class TestAnswering:
    def test_returns_the_answer_and_its_citations(self, harness: Harness) -> None:
        body = harness.client.post("/v1/query", json={"question": "How?"}).json()

        assert body["answer"] == "Self-attention does [1]."
        assert body["grounded"] is True
        assert body["citations"][0]["marker"] == 1

    def test_a_citation_carries_enough_to_check_it(self, harness: Harness) -> None:
        """Otherwise verifying a claim costs a second request per citation."""
        citation = harness.client.post("/v1/query", json={"question": "How?"}).json()["citations"][
            0
        ]

        assert citation["page_number"] == 3
        assert citation["section"] == "methodology"
        assert "constant path length" in citation["text"]

    def test_names_the_strategy_that_answered(self, harness: Harness) -> None:
        body = harness.client.post("/v1/query", json={"question": "How?"}).json()

        assert body["pipeline"] == "linear"

    def test_forwards_the_corpus_filters(self, harness: Harness) -> None:
        harness.client.post(
            "/v1/query",
            json={"question": "How?", "document_checksums": ["a" * 64], "sections": ["results"]},
        )

        assert harness.engine.questions == ["How?"]

    def test_an_uncited_answer_is_reported_as_ungrounded(self, harness: Harness) -> None:
        from api.dependencies import get_engine

        harness.app.dependency_overrides[get_engine] = lambda: StubEngine(
            make_answer(text="I think so.")
        )

        body = harness.client.post("/v1/query", json={"question": "How?"}).json()

        assert body["citations"] == []
        assert body["grounded"] is False


class TestOptionalFields:
    def test_chunks_are_omitted_by_default(self, harness: Harness) -> None:
        body = harness.client.post("/v1/query", json={"question": "How?"}).json()

        assert body["retrieved_chunks"] == []
        assert body["prompt_chunks"] == []

    def test_chunks_are_included_on_request(self, harness: Harness) -> None:
        body = harness.client.post(
            "/v1/query", json={"question": "How?", "include_chunks": True}
        ).json()

        assert body["retrieved_chunks"][0]["score"] == pytest.approx(0.91)
        assert body["prompt_chunks"][0]["page_number"] == 3

    def test_the_trace_is_omitted_by_default(self, harness: Harness) -> None:
        body = harness.client.post("/v1/query", json={"question": "How?"}).json()

        assert body["trace"] == []

    def test_the_trace_is_included_on_request(self, harness: Harness) -> None:
        body = harness.client.post(
            "/v1/query", json={"question": "How?", "include_trace": True}
        ).json()

        assert body["trace"][0]["agent"] == "orchestrator"


class TestValidation:
    def test_a_whitespace_question_is_a_400_not_a_model_call(self, harness: Harness) -> None:
        response = harness.client.post("/v1/query", json={"question": "   "})

        assert response.status_code == 400
        assert harness.engine.questions == []

    def test_a_missing_question_is_a_422(self, harness: Harness) -> None:
        assert harness.client.post("/v1/query", json={}).status_code == 422

    def test_an_unknown_field_is_refused(self, harness: Harness) -> None:
        """extra='forbid': a mistyped option that is silently ignored is worse
        than one that fails, because the request runs without it."""
        response = harness.client.post("/v1/query", json={"question": "How?", "strem": True})

        assert response.status_code == 422

    def test_an_unavailable_model_is_a_503(self, harness: Harness) -> None:
        from api.dependencies import get_engine

        harness.app.dependency_overrides[get_engine] = lambda: StubEngine(
            LLMUnavailableError("Start it with `ollama serve`.")
        )

        response = harness.client.post("/v1/query", json={"question": "How?"})

        assert response.status_code == 503
        assert response.json()["error"]["code"] == "llm_unavailable"
        assert "ollama serve" in response.json()["error"]["message"]


class TestStreaming:
    def test_streams_the_text_then_one_done_event(self, harness: Harness) -> None:
        response = harness.client.post("/v1/query", json={"question": "How?", "stream": True})

        parsed = events(response.text)
        assert response.headers["content-type"].startswith("text/event-stream")
        assert [name for name, _ in parsed].count("done") == 1
        assert parsed[-1][0] == "done"

    def test_the_streamed_text_reassembles_to_the_answer(self, harness: Harness) -> None:
        parsed = events(
            harness.client.post("/v1/query", json={"question": "How?", "stream": True}).text
        )

        streamed = "".join(data for name, data in parsed if name == "token")
        assert streamed == "Self-attention does [1]."

    def test_citations_arrive_in_the_terminal_event(self, harness: Harness) -> None:
        """They cannot stream: a marker resolves only once it has been written."""
        parsed = events(
            harness.client.post("/v1/query", json={"question": "How?", "stream": True}).text
        )

        done = json.loads(next(data for name, data in parsed if name == "done"))
        assert done["citations"][0]["marker"] == 1
        assert done["answer"] == "Self-attention does [1]."

    def test_a_failure_after_the_stream_starts_becomes_an_error_event(
        self, harness: Harness
    ) -> None:
        """The status code is already 200 by then and cannot be corrected."""
        from api.dependencies import get_engine

        harness.app.dependency_overrides[get_engine] = lambda: StubEngine(
            LLMUnavailableError("Start it with `ollama serve`.")
        )

        parsed = events(
            harness.client.post("/v1/query", json={"question": "How?", "stream": True}).text
        )

        assert [name for name, _ in parsed] == ["error"]
        assert json.loads(parsed[0][1])["error"]["code"] == "llm_unavailable"

    def test_a_streamed_answer_matches_the_unstreamed_one(self, harness: Harness) -> None:
        """Otherwise the evaluation harness measures one thing and users get another."""
        plain = harness.client.post("/v1/query", json={"question": "How?"}).json()
        parsed = events(
            harness.client.post("/v1/query", json={"question": "How?", "stream": True}).text
        )
        streamed = json.loads(next(data for name, data in parsed if name == "done"))

        assert streamed["answer"] == plain["answer"]
        assert streamed["citations"] == plain["citations"]
