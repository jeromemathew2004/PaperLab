"""The fallback chain, and the one distinction it exists to make.

Switching on a spent quota keeps a long evaluation alive. Switching on "this
model is gone" is how a pipeline configured for free models starts billing
someone. These tests are mostly about the second case: that the chain refuses to
move on from anything except a rate limit, whatever the error looks like.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel

from core.llm.base import LLMProvider, LLMUnavailableError
from core.llm.errors import LLMModelUnavailableError, LLMRateLimitError
from core.llm.fallback import FallbackProvider


class Schema(BaseModel):
    value: str = "ok"


class StubProvider(LLMProvider):
    """Answers, or raises whatever a test asked it to."""

    def __init__(
        self,
        label: str,
        *,
        error: Exception | None = None,
        tools: bool = True,
        valid: bool = True,
    ) -> None:
        self.label = label
        self._error = error
        self._tools = tools
        self._valid = valid
        self.calls = 0

    @property
    def name(self) -> str:
        return self.label

    @property
    def model_id(self) -> str:
        return f"{self.label}-model"

    @property
    def supports_tools(self) -> bool:
        return self._tools

    @property
    def chat_model(self) -> BaseChatModel:  # pragma: no cover - not exercised
        raise AssertionError("The chain routes through complete/stream/structured.")

    def validate(self) -> None:
        if not self._valid:
            raise LLMUnavailableError(f"{self.label} is not configured.")

    def _run(self) -> None:
        self.calls += 1
        if self._error is not None:
            raise self._error

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        self._run()
        return f"answer from {self.label}"

    def structured(self, prompt: str, schema: type, *, system: str | None = None):  # type: ignore[no-untyped-def]
        self._run()
        return schema(value=self.label)

    def stream(self, prompt: str, *, system: str | None = None) -> Iterator[str]:
        self._run()
        return iter(["from ", self.label])


def rate_limited(label: str) -> StubProvider:
    return StubProvider(label, error=LLMRateLimitError(f"{label} quota spent"))


class TestFallingBack:
    def test_uses_the_first_backend_that_answers(self) -> None:
        primary, secondary = StubProvider("groq"), StubProvider("ollama")

        answer = FallbackProvider([primary, secondary]).complete("q")

        assert answer == "answer from groq"
        assert secondary.calls == 0

    def test_moves_on_when_the_primary_is_rate_limited(self) -> None:
        primary, secondary = rate_limited("groq"), StubProvider("ollama")

        answer = FallbackProvider([primary, secondary]).complete("q")

        assert answer == "answer from ollama"
        assert primary.calls == 1

    def test_walks_the_whole_chain(self) -> None:
        first, second, third = (
            rate_limited("groq"),
            rate_limited("openrouter"),
            StubProvider("ollama"),
        )

        answer = FallbackProvider([first, second, third]).complete("q")

        assert answer == "answer from ollama"

    def test_structured_output_falls_back_too(self) -> None:
        """The agents depend on this path more than on plain completion."""
        chain = FallbackProvider([rate_limited("groq"), StubProvider("ollama")])

        assert chain.structured("q", Schema).value == "ollama"

    def test_every_backend_exhausted_is_one_clear_error(self) -> None:
        chain = FallbackProvider([rate_limited("groq"), rate_limited("ollama")])

        with pytest.raises(LLMUnavailableError, match="Every backend in the chain"):
            chain.complete("q")


class TestRefusingToFallBack:
    def test_a_retired_model_stops_the_chain(self) -> None:
        """The rule that keeps a free-tier configuration free."""
        primary = StubProvider("groq", error=LLMModelUnavailableError("model retired"))
        secondary = StubProvider("ollama")

        with pytest.raises(LLMModelUnavailableError):
            FallbackProvider([primary, secondary]).complete("q")

        assert secondary.calls == 0, "a gone model must not cascade onto another backend"

    def test_an_unrecognised_error_stops_the_chain(self) -> None:
        """Unknown failures are treated as not-retryable: the failure mode is a
        run that stops, never one that spends."""
        primary = StubProvider("groq", error=RuntimeError("something odd"))
        secondary = StubProvider("ollama")

        with pytest.raises(RuntimeError):
            FallbackProvider([primary, secondary]).complete("q")

        assert secondary.calls == 0

    def test_a_bad_request_stops_the_chain(self) -> None:
        primary = StubProvider("groq", error=ValueError("malformed prompt"))

        with pytest.raises(ValueError):
            FallbackProvider([primary, StubProvider("ollama")]).complete("q")


class TestStreaming:
    def test_falls_back_when_the_limit_hits_before_the_first_token(self) -> None:
        chain = FallbackProvider([rate_limited("groq"), StubProvider("ollama")])

        assert "".join(chain.stream("q")) == "from ollama"

    def test_the_first_delta_is_fetched_eagerly(self) -> None:
        """Otherwise the generator would not touch the network until iterated,
        by which point the response has already been handed to the caller."""
        primary = rate_limited("groq")
        chain = FallbackProvider([primary, StubProvider("ollama")])

        chain.stream("q")

        assert primary.calls == 1, "the limit must surface before the caller iterates"


class TestIdentity:
    def test_names_the_whole_chain(self) -> None:
        """A metric compared across runs with different backends available is
        not a comparison, so the config hash has to see all of them."""
        chain = FallbackProvider([StubProvider("groq"), StubProvider("ollama")])

        assert chain.name == "fallback(groq,ollama)"

    def test_reports_the_head_model(self) -> None:
        chain = FallbackProvider([StubProvider("groq"), StubProvider("ollama")])

        assert chain.model_id == "groq-model"

    def test_claims_tool_support_only_if_every_backend_has_it(self) -> None:
        """The orchestrator branches on this once and cannot re-decide after a
        fallback, so the conservative reading is the safe one."""
        mixed = FallbackProvider([StubProvider("groq"), StubProvider("ollama", tools=False)])

        assert mixed.supports_tools is False

    def test_validate_passes_if_any_backend_can_serve(self) -> None:
        chain = FallbackProvider([StubProvider("groq", valid=False), StubProvider("ollama")])

        chain.validate()

    def test_validate_reports_every_reason_when_none_can(self) -> None:
        chain = FallbackProvider(
            [StubProvider("groq", valid=False), StubProvider("ollama", valid=False)]
        )

        with pytest.raises(LLMUnavailableError, match="groq.*ollama"):
            chain.validate()

    def test_an_empty_chain_is_a_configuration_error(self) -> None:
        with pytest.raises(ValueError, match="at least one backend"):
            FallbackProvider([])
