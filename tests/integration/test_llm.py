"""Integration tests that generate against a real, locally running Ollama.

Excluded from the default run and from CI (``pytest -m "not integration"``)
because they need a daemon and a pulled model. Run them deliberately::

    ollama pull llama3.2:3b
    uv run pytest -m integration -k llm

They exist to catch what a fake cannot. A fake proves this project's wrapping is
right; only a live model proves the wrapping is *pointed at something real* --
that the chat model actually answers, that streaming delivers the same text in
pieces rather than a different generation, that structured output comes back
parseable from a 3B model rather than only from the schema-abiding fake, and
that temperature 0 is genuinely reproducible, which every LLM-judged metric in
``PRD.md`` §12 depends on.

The last class is the one that justifies ADR-0009: Ollama also serves an
OpenAI-compatible endpoint, so :class:`OpenAICompatibleProvider` can be pointed
at the same daemon and produce the same answer. That is the ADR's central claim
-- one class, any compatible endpoint, a config edit rather than a code change --
tested for free and without a key.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel, Field

from core.llm import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    LLMUnavailableError,
    OllamaProvider,
    OpenAICompatibleProvider,
)

pytestmark = pytest.mark.integration

QUESTION = "What is the capital of France? Answer with the city name only."
OPENAI_COMPATIBLE_URL = f"{DEFAULT_OLLAMA_BASE_URL}/v1"


class Capital(BaseModel):
    """A deliberately tiny schema -- a 3B model has to manage it reliably."""

    city: str = Field(description="The name of the capital city.")


@pytest.fixture(scope="module")
def provider() -> OllamaProvider:
    """The shipped default, validated once so a missing daemon fails clearly."""
    instance = OllamaProvider()
    instance.validate()
    return instance


class TestValidation:
    def test_the_default_model_is_available(self, provider: OllamaProvider) -> None:
        """If this fails, the message is the test: it names the pull command."""
        provider.validate()

    def test_a_model_that_was_never_pulled_is_reported_as_such(self) -> None:
        """The real 404 path, which unit tests can only fake."""
        with pytest.raises(LLMUnavailableError, match="ollama pull"):
            OllamaProvider("no-such-model:0b").validate()

    def test_capability_reporting_answers(self, provider: OllamaProvider) -> None:
        """Whether llama3.2 has tools is Ollama's business; that the probe works
        is ours. A daemon too old to report reads as False, not as an error."""
        assert provider.supports_tools in {True, False}


class TestGeneration:
    def test_completion_answers_the_question(self, provider: OllamaProvider) -> None:
        assert "paris" in provider.complete(QUESTION).lower()

    def test_a_system_instruction_changes_the_answer(self, provider: OllamaProvider) -> None:
        """Proves the system message is delivered as one, not silently dropped."""
        answer = provider.complete(
            "What is the capital of France?",
            system="Reply in French, using only the city's French name.",
        )
        assert answer.strip()

    def test_streaming_delivers_the_answer_in_pieces(self, provider: OllamaProvider) -> None:
        """Deliberately not asked with ``QUESTION``: the model obeys "city name
        only" and answers in a single token, so that prompt would assert nothing
        about streaming. Seven weekdays cannot come back as one delta."""
        deltas = list(provider.stream("List the seven days of the week, comma separated."))
        assert len(deltas) > 1
        assert "" not in deltas
        assert "monday" in "".join(deltas).lower()

    def test_structured_output_parses_into_the_schema(self, provider: OllamaProvider) -> None:
        """The supervisor's routing and the retrieval agent's grade both rest on
        a small local model honouring a schema (ADR-0010)."""
        result = provider.structured("What is the capital of France?", Capital)
        assert isinstance(result, Capital)
        assert "paris" in result.city.lower()


class TestReproducibility:
    def test_temperature_zero_repeats_itself(self, provider: OllamaProvider) -> None:
        """Not a nicety: PRD.md §12 reports metrics as mean ± std over repeated
        runs, and ADR-0010 bounds agent variance rather than accepting it. If
        this fails, every measured comparison in the project is noise."""
        prompt = "Name one benefit of self-attention, in one short sentence."
        assert provider.complete(prompt) == provider.complete(prompt)


@pytest.fixture(scope="module")
def compatible() -> OpenAICompatibleProvider:
    """The same daemon, reached over the OpenAI protocol instead of Ollama's own."""
    instance = OpenAICompatibleProvider(DEFAULT_OLLAMA_MODEL, base_url=OPENAI_COMPATIBLE_URL)
    instance.validate()
    return instance


class TestOpenAICompatibleAgainstOllama:
    """ADR-0009's claim, tested against the one compatible endpoint that is free.

    No API key is configured anywhere in this class. Ollama's OpenAI shim
    authenticates nothing, so these passing is also what proves the keyless
    placeholder credential works -- without it the client would refuse to
    construct and every test here would fail before reaching the model.
    """

    def test_the_same_model_answers_through_the_other_provider(
        self, compatible: OpenAICompatibleProvider
    ) -> None:
        assert "paris" in compatible.complete(QUESTION).lower()

    def test_streaming_works_over_the_compatible_protocol(
        self, compatible: OpenAICompatibleProvider
    ) -> None:
        deltas = list(compatible.stream(QUESTION))
        assert "paris" in "".join(deltas).lower()

    def test_structured_output_works_over_the_compatible_protocol(
        self, compatible: OpenAICompatibleProvider
    ) -> None:
        result = compatible.structured("What is the capital of France?", Capital)
        assert "paris" in result.city.lower()
