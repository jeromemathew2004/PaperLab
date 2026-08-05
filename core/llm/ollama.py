"""Ollama -- the default provider: local, free, and no API key (ADR-0009).

Being the default is what preserves ADR-0002's guarantee after it was
superseded: an untouched checkout runs the whole pipeline at zero metered cost,
so pointing at a hosted endpoint is opt-in rather than assumed.

Generation goes through ``langchain-ollama``'s ``ChatOllama``, per ADR-0008.
Startup validation does **not**: it talks to the ``ollama`` client directly (a
first-class dependency, declared for exactly this) because one ``show`` call
answers all three questions at once -- is the daemon reachable, is the model
pulled, and what can the model do -- and because the library's own
``validate_model_on_init`` reports those failures as two different exception
types, one of them wrapped by Pydantic into a validator error. Callers here need
a single :class:`~core.llm.base.LLMUnavailableError` carrying a message that
names the fix, so the check is ours and the generation path stays the library's.

**Nothing here ever downloads a model.** ``show`` inspects; ``pull`` is never
called. A missing model is an error telling the operator which ``ollama pull``
to run, not a silent multi-gigabyte download inside a request.
"""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_ollama import ChatOllama
from ollama import Client, ResponseError

from core.llm.base import DEFAULT_TEMPERATURE, LLMProvider, LLMUnavailableError
from core.registry import register

__all__ = ["DEFAULT_OLLAMA_BASE_URL", "DEFAULT_OLLAMA_MODEL", "OllamaProvider"]

DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
"""The v1 default model, matching ``configs/default.yaml``.

Small enough for the laptop-CPU budget ADR-0005 targets. Its size is also why
:attr:`OllamaProvider.supports_tools` is probed rather than assumed -- models
this small are the first to lack tool calling.
"""

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
"""Where Ollama listens unless it was told otherwise."""

_TOOLS_CAPABILITY = "tools"
"""The capability name Ollama reports for models that can be given tools."""


@register("llm", "ollama")
class OllamaProvider(LLMProvider):
    """Generates against a locally running Ollama daemon.

    Args:
        model: An Ollama model tag, which must already be pulled -- see the
            module docstring on why it is never pulled for you.
        base_url: Where the daemon listens.
        temperature: Sampling temperature; see
            :data:`~core.llm.base.DEFAULT_TEMPERATURE` for why it defaults to 0.

    Raises:
        ValueError: If ``model`` or ``base_url`` is blank, or ``temperature`` is
            negative.
    """

    def __init__(
        self,
        model: str = DEFAULT_OLLAMA_MODEL,
        *,
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        temperature: float = DEFAULT_TEMPERATURE,
    ) -> None:
        if not model or not model.strip():
            raise ValueError("model must be a non-empty Ollama model tag.")
        if not base_url or not base_url.strip():
            raise ValueError("base_url must be a non-empty URL.")
        if temperature < 0:
            raise ValueError(f"temperature must not be negative; got {temperature}.")
        self._model = model
        self._base_url = base_url
        self._temperature = temperature
        self._chat_model: BaseChatModel | None = None
        self._capabilities: frozenset[str] | None = None

    @property
    def name(self) -> str:
        """The registry name: ``ollama``."""
        return "ollama"

    @property
    def model_id(self) -> str:
        """The Ollama model tag, e.g. ``llama3.2:3b``."""
        return self._model

    @property
    def base_url(self) -> str:
        """Where this provider expects the daemon."""
        return self._base_url

    @property
    def temperature(self) -> float:
        """The sampling temperature every call uses."""
        return self._temperature

    @property
    def supports_tools(self) -> bool:
        """Whether the daemon reports this model as tool-capable.

        Read from the model's own capability list rather than guessed from its
        name, and cached for the life of the provider. A daemon too old to report
        capabilities reads as ``False``, which routes the orchestrator down the
        structured-output path -- the one that works on every backend.

        Raises:
            LLMUnavailableError: If the daemon or model cannot be reached. A
                capability question about an unusable backend has no honest answer.
        """
        if self._capabilities is None:
            self._capabilities = self._probe_capabilities()
        return _TOOLS_CAPABILITY in self._capabilities

    @property
    def chat_model(self) -> BaseChatModel:
        """The ``ChatOllama`` this provider generates through, built once."""
        if self._chat_model is None:
            self._chat_model = ChatOllama(
                model=self._model,
                base_url=self._base_url,
                temperature=self._temperature,
                # Validation is validate()'s job -- see the module docstring.
                # Pinned rather than left to the library default so a change
                # there cannot quietly add a second check that fails with a
                # different exception type.
                validate_model_on_init=False,
            )
        return self._chat_model

    def validate(self) -> None:
        """Confirm the daemon is reachable and the model is pulled.

        One ``show`` call covers both, and its answer also carries the model's
        capabilities -- which is why :attr:`supports_tools` is populated here
        rather than by a second round trip.

        Raises:
            LLMUnavailableError: If the daemon is unreachable or the model is not
                installed. The message names the command that fixes it.
        """
        self._capabilities = self._probe_capabilities()

    def _probe_capabilities(self) -> frozenset[str]:
        """Ask the daemon what this model can do, translating every failure."""
        try:
            response = Client(host=self._base_url).show(self._model)
        except ConnectionError as error:
            raise LLMUnavailableError(
                f"Cannot reach Ollama at {self._base_url}. Install it from "
                "https://ollama.com/download and start it with `ollama serve`, or "
                "configure a different llm provider in configs/default.yaml."
            ) from error
        except ResponseError as error:
            if error.status_code == 404:
                raise LLMUnavailableError(
                    f"Ollama model {self._model!r} is not installed. "
                    f"Pull it with `ollama pull {self._model}`."
                ) from error
            raise LLMUnavailableError(
                f"Ollama at {self._base_url} rejected a request for {self._model!r}: {error}"
            ) from error
        return frozenset(response.capabilities or ())
