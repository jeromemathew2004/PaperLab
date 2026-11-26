"""Unit tests for the shared provider behaviour.

Completion, streaming and structured output are implemented once on
:class:`~core.llm.base.LLMProvider` against a LangChain ``BaseChatModel``, so
they are tested once here through a provider whose chat model is a fake. Nothing
in this file reaches the network.

The fake extends LangChain's own ``GenericFakeChatModel`` rather than
reimplementing a chat model: what these tests need to assert is not that
LangChain generates, but that *this project's* wrapping of it is right --
that a system instruction stays a separate message rather than being glued onto
the prompt, that an empty prompt is rejected at the call site rather than inside
a half-streamed response, and that structured output comes back as the declared
type.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, Field

from core.llm.base import DEFAULT_TEMPERATURE, LLMProvider


class Intent(BaseModel):
    """Stands in for the supervisor's enum-constrained routing output."""

    label: str = Field(description="The routed intent.")


class RecordingChatModel(GenericFakeChatModel):
    """A fake chat model that records what it was asked.

    ``_stream`` delegates to ``_generate`` inside the parent class, so recording
    in one place covers both paths without double-counting.
    """

    calls: list[list[BaseMessage]] = Field(default_factory=list)
    schemas: list[Any] = Field(default_factory=list)
    structured_result: Any = None

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    def with_structured_output(
        self,
        schema: dict[str, Any] | type,
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, dict[str, Any] | BaseModel]:
        self.schemas.append(schema)

        def respond(messages: LanguageModelInput) -> dict[str, Any] | BaseModel:
            assert isinstance(messages, list)
            self.calls.append(list(messages))
            assert isinstance(self.structured_result, BaseModel)
            return self.structured_result

        return RunnableLambda(respond)


class StubProvider(LLMProvider):
    """The minimum a provider must supply: identity, capability, a chat model."""

    def __init__(self, chat_model: BaseChatModel, *, supports_tools: bool = True) -> None:
        self._chat_model = chat_model
        self._supports_tools = supports_tools

    @property
    def name(self) -> str:
        return "stub"

    @property
    def model_id(self) -> str:
        return "stub-model"

    @property
    def supports_tools(self) -> bool:
        return self._supports_tools

    @property
    def chat_model(self) -> BaseChatModel:
        return self._chat_model

    def validate(self) -> None:
        return None


def make_provider(*responses: str) -> tuple[StubProvider, RecordingChatModel]:
    """A provider whose model answers with ``responses``, in order."""
    chat_model = RecordingChatModel(messages=iter(list(responses)))
    return StubProvider(chat_model), chat_model


class TestDefaults:
    def test_temperature_defaults_to_zero(self) -> None:
        """Reproducibility is load-bearing: PRD.md §12 reports metrics as mean ± std,
        and ADR-0010 bounds agent non-determinism rather than accepting it."""
        assert DEFAULT_TEMPERATURE == 0.0


class TestComplete:
    def test_returns_the_response_text(self) -> None:
        provider, _ = make_provider("Attention scales quadratically.")
        assert provider.complete("How does attention scale?") == "Attention scales quadratically."

    def test_prompt_is_sent_as_a_human_message(self) -> None:
        provider, chat_model = make_provider("ok")
        provider.complete("How does attention scale?")
        (messages,) = chat_model.calls
        assert messages == [HumanMessage("How does attention scale?")]

    def test_system_instruction_is_a_separate_message(self) -> None:
        """Not concatenated onto the prompt: chat models weight the two
        differently, and keeping them apart is what stops retrieved chunk text --
        untrusted data, PRD.md §13 -- from landing in the instruction slot."""
        provider, chat_model = make_provider("ok")
        provider.complete("Question?", system="Answer only from the context.")
        (messages,) = chat_model.calls
        assert messages == [
            SystemMessage("Answer only from the context."),
            HumanMessage("Question?"),
        ]

    def test_structured_response_content_is_flattened_to_text(self) -> None:
        """Some backends return content blocks rather than a bare string; the
        pipeline downstream of this only ever wants text."""
        chat_model = RecordingChatModel(
            messages=iter([AIMessage(content=[{"type": "text", "text": "hello"}])])
        )
        assert StubProvider(chat_model).complete("Question?") == "hello"

    @pytest.mark.parametrize("system", ["", "   ", None])
    def test_absent_system_instruction_sends_no_system_message(self, system: str | None) -> None:
        provider, chat_model = make_provider("ok")
        provider.complete("Question?", system=system)
        (messages,) = chat_model.calls
        assert [type(message) for message in messages] == [HumanMessage]


class TestStream:
    def test_yields_the_response_in_pieces(self) -> None:
        provider, _ = make_provider("Attention scales quadratically.")
        deltas = list(provider.stream("How does attention scale?"))
        assert len(deltas) > 1
        assert "".join(deltas) == "Attention scales quadratically."

    def test_empty_deltas_are_skipped(self) -> None:
        """A caller forwarding these to SSE must never emit an empty event."""
        provider, _ = make_provider(" leading space")
        assert "" not in list(provider.stream("Question?"))

    def test_system_instruction_reaches_the_model(self) -> None:
        provider, chat_model = make_provider("ok")
        list(provider.stream("Question?", system="Be terse."))
        (messages,) = chat_model.calls
        assert messages[0] == SystemMessage("Be terse.")

    def test_an_invalid_prompt_fails_at_the_call_site(self) -> None:
        """Not on first next(): an endpoint that has already begun streaming
        cannot turn a mid-response exception into a clean error status."""
        provider, _ = make_provider("ok")
        with pytest.raises(ValueError, match="empty prompt"):
            provider.stream("")

    def test_nothing_is_generated_when_validation_fails(self) -> None:
        provider, chat_model = make_provider("ok")
        with pytest.raises(ValueError):
            provider.stream("   ")
        assert chat_model.calls == []


class TestStructured:
    def test_returns_an_instance_of_the_declared_schema(self) -> None:
        provider, chat_model = make_provider()
        chat_model.structured_result = Intent(label="literature_review")
        result = provider.structured("Compare these papers.", Intent)
        assert isinstance(result, Intent)
        assert result.label == "literature_review"

    def test_the_schema_is_handed_to_the_model(self) -> None:
        provider, chat_model = make_provider()
        chat_model.structured_result = Intent(label="qa")
        provider.structured("Question?", Intent)
        assert chat_model.schemas == [Intent]

    def test_system_instruction_reaches_the_model(self) -> None:
        provider, chat_model = make_provider()
        chat_model.structured_result = Intent(label="qa")
        provider.structured("Question?", Intent, system="Route this.")
        (messages,) = chat_model.calls
        assert messages == [SystemMessage("Route this."), HumanMessage("Question?")]


class TestPromptValidation:
    @pytest.mark.parametrize("prompt", ["", "   ", "\n\t"])
    def test_complete_rejects_an_empty_prompt(self, prompt: str) -> None:
        """An empty prompt still costs a round trip and returns free association."""
        provider, _ = make_provider("ok")
        with pytest.raises(ValueError, match="empty prompt"):
            provider.complete(prompt)

    @pytest.mark.parametrize("prompt", ["", "   ", "\n\t"])
    def test_structured_rejects_an_empty_prompt(self, prompt: str) -> None:
        provider, _ = make_provider()
        with pytest.raises(ValueError, match="empty prompt"):
            provider.structured(prompt, Intent)

    def test_nothing_is_generated_when_validation_fails(self) -> None:
        provider, chat_model = make_provider("ok")
        with pytest.raises(ValueError):
            provider.complete("")
        assert chat_model.calls == []
