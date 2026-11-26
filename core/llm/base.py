"""The provider interface every LLM call in the project goes through.

An :class:`LLMProvider` answers two different callers with the same object:

*The generation pipeline* wants text -- :meth:`~LLMProvider.complete` for an
answer, :meth:`~LLMProvider.stream` for the SSE endpoint, and
:meth:`~LLMProvider.structured` for anything whose shape matters (citations,
intent labels, retrieval grades). Those three are implemented **once, here**,
against a LangChain ``BaseChatModel``, because ADR-0009 has both providers wrap
one. A provider therefore has to supply only what genuinely differs per backend:
how to build the chat model, how to check it can serve, and what it can do.

*The agent layer* wants the chat model itself. LangGraph's agent constructors
consume a ``BaseChatModel``, so :attr:`~LLMProvider.chat_model` is exposed
rather than hidden -- that is what lets the provider layer plug into the agent
layer with no adapter, and it is why wrapping LangChain (rather than raw HTTP)
is the whole point of ADR-0009 rather than an implementation detail.

:attr:`~LLMProvider.supports_tools` is a *capability*, not documentation. Not
every model or endpoint implements tool calling, and the small local models that
make the zero-cost default possible are exactly the ones that lack it. The
orchestrator (ADR-0010) branches on this flag to choose real tool calling or
constrained structured-output routing, instead of discovering at runtime that a
backend silently ignored a ``tools`` payload.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

__all__ = ["DEFAULT_TEMPERATURE", "LLMProvider", "LLMUnavailableError"]

DEFAULT_TEMPERATURE = 0.0
"""Sampling temperature when a caller does not say.

Zero everywhere, and not a stylistic preference: the evaluation harness reports
LLM-judged metrics as mean ± std over repeated runs (``PRD.md`` §12), and the
agent layer bounds its non-determinism rather than accepting it (ADR-0010).
A non-zero default would put sampling noise into every measurement the project
exists to make.
"""

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class LLMUnavailableError(RuntimeError):
    """The configured backend cannot serve requests at all.

    Distinct from a bad request or a model's poor answer: this means the daemon
    is not running, the model was never pulled, or the endpoint is unreachable --
    a deployment problem with an operator-facing fix, which is why the message
    is expected to name that fix. Callers (API startup, the pipeline builder)
    branch on it to fail fast with something actionable instead of surfacing a
    connection stack trace on a user's first question.
    """


class LLMProvider(ABC):
    """A text-generation backend, addressed uniformly regardless of vendor.

    Implementations are expected to be cheap to construct and to reach the
    network only when asked: the API process and the test suite both build
    providers they may never call. :meth:`validate` is the deliberate moment to
    pay that cost.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """The registry name this provider is configured by (e.g. ``ollama``).

        Recorded alongside :attr:`model_id` in the evaluation config hash, so a
        metric is never silently compared across two different backends
        (ADR-0009).
        """

    @property
    @abstractmethod
    def model_id(self) -> str:
        """The backend's own identifier for the model (e.g. ``llama3.2:3b``)."""

    @property
    @abstractmethod
    def supports_tools(self) -> bool:
        """Whether this model *and* endpoint can be given tools to call.

        See the module docstring: the orchestrator branches on this rather than
        assuming parity across backends.
        """

    @property
    @abstractmethod
    def chat_model(self) -> BaseChatModel:
        """The underlying LangChain chat model, for LangGraph to consume directly."""

    @abstractmethod
    def validate(self) -> None:
        """Make the provider ready to serve, or explain why it cannot.

        Called at startup so a misconfiguration surfaces before a user's first
        question. What is actually checkable differs per backend -- a local
        daemon can be interrogated for installed models, an arbitrary
        OpenAI-compatible URL cannot -- so implementations document their own
        coverage rather than pretending to a uniform guarantee.

        Raises:
            LLMUnavailableError: If the backend cannot serve requests, with a
                message naming the fix.
        """

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        """Generate a complete response.

        Args:
            prompt: The user-side prompt. For the linear pipeline this is the
                rendered template with retrieved chunks already in it.
            system: Optional system instruction, sent as a separate message
                rather than glued onto the prompt -- chat models are trained to
                weight the two differently, and keeping them apart is also what
                stops retrieved chunk text (untrusted data, ``PRD.md`` §13) from
                landing in the instruction slot.

        Returns:
            The response text, with any structured content flattened.

        Raises:
            ValueError: If ``prompt`` is empty or whitespace-only.
        """
        return self.chat_model.invoke(_build_messages(prompt, system)).text

    def stream(self, prompt: str, *, system: str | None = None) -> Iterator[str]:
        """Generate a response as it arrives, one text delta at a time.

        Args and exceptions match :meth:`complete`. Validation happens before
        the iterator is returned, not on first ``next()``, so a bad call fails
        at the call site rather than inside the endpoint already streaming a
        response.

        Yields:
            Non-empty text deltas. Chunks carrying only metadata (tool-call
            fragments, usage) are skipped, so a caller forwarding these to SSE
            never emits an empty event.
        """
        return self._stream_text(_build_messages(prompt, system))

    def structured(
        self,
        prompt: str,
        schema: type[SchemaT],
        *,
        system: str | None = None,
    ) -> SchemaT:
        """Generate a response validated against a Pydantic model.

        LLM output is a process edge, so it is parsed into a declared shape
        rather than trusted as text (ADR-0007). This is what makes the
        supervisor's intent routing enum-constrained and the retrieval agent's
        grade a boolean instead of prose to be regex'd (ADR-0010).

        Args:
            prompt: The user-side prompt.
            schema: The Pydantic model the response must satisfy. Its field
                descriptions are sent to the model as the schema, so they are
                prompt text -- write them for the model, not only for readers.
            system: Optional system instruction.

        Returns:
            An instance of ``schema``.

        Raises:
            ValueError: If ``prompt`` is empty or whitespace-only.
            LLMUnavailableError: If the backend cannot serve requests.
        """
        result = self.chat_model.with_structured_output(schema).invoke(
            _build_messages(prompt, system)
        )
        if not isinstance(result, schema):  # pragma: no cover - library contract
            raise TypeError(
                f"{self.name} returned {type(result).__name__} for structured output; "
                f"expected {schema.__name__}."
            )
        return result

    def _stream_text(self, messages: list[BaseMessage]) -> Iterator[str]:
        """Yield the non-empty text deltas of a streamed response."""
        for chunk in self.chat_model.stream(messages):
            if chunk.text:
                yield chunk.text


def _build_messages(prompt: str, system: str | None) -> list[BaseMessage]:
    """Turn a prompt (and optional system instruction) into a chat message list.

    Raises:
        ValueError: If ``prompt`` is empty or whitespace-only. An empty prompt
            still costs a round trip and returns whatever the model free-associates
            into, so it is treated as a caller bug rather than passed through.
    """
    if not prompt.strip():
        raise ValueError("Cannot generate from an empty prompt.")
    messages: list[BaseMessage] = []
    if system is not None and system.strip():
        messages.append(SystemMessage(system))
    messages.append(HumanMessage(prompt))
    return messages
