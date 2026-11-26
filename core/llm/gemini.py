"""Google Gemini, as a native provider rather than through the compatible shim.

Google does expose an OpenAI-compatible endpoint, so this could have been a
preset like OpenRouter and Groq. It is not, for two reasons that matter to this
project: the compatibility layer lags the native API on structured output --
which the supervisor, the retrieval grader and the review synthesiser all depend
on -- and its error responses are reshaped, which would defeat the rate-limit
versus retired-model distinction in :mod:`core.llm.errors` that decides whether
a run may fall back.

**It is also the worked example for ADR-0009's claim** that a new vendor is a
new class implementing one interface, not a change to the pipeline. Nothing
outside this module and the composition root knows Gemini exists.

**The default model is an alias, deliberately.** ``gemini-flash-latest`` tracks
whatever the current flash model is, so it cannot rot the way a pinned name
does. That is not hypothetical here: ``gemini-2.5-flash`` and
``gemini-2.5-flash-lite`` both return "no longer available to new users" on a
key issued today, while still being listed by the models endpoint. Listing a
model is not evidence it can be called.
"""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI

from core.llm.base import DEFAULT_TEMPERATURE, LLMProvider, LLMUnavailableError
from core.llm.credentials import key_from_config
from core.registry import register

__all__ = ["API_KEY_ENV_VAR", "DEFAULT_MODEL", "GeminiProvider"]

API_KEY_ENV_VAR = "GEMINI_API_KEY"
"""Where the key is read from. Environment only, never committed config."""

DEFAULT_MODEL = "gemini-flash-latest"
"""The free-tier reference model, verified callable rather than assumed.

An alias rather than a pinned version, so it survives Google retiring a specific
release. Declared once, here, so no other module names a Gemini model --
``AppSettings.llm_model`` overrides it and the evaluation harness treats it as a
reference point to vary, not a constant.
"""


@register("llm", "gemini")
class GeminiProvider(LLMProvider):
    """Google's Gemini API.

    Args:
        model: Gemini model id. Defaults to :data:`DEFAULT_MODEL`.
        api_key: ``None`` reads :data:`API_KEY_ENV_VAR`.
        temperature: Zero by default, like every provider here -- the evaluation
            harness reports metrics over repeated runs and cannot afford
            sampling noise it did not ask for.

    Raises:
        ValueError: If ``model`` is empty.
    """

    API_KEY_ENV_VAR = API_KEY_ENV_VAR
    """Declared on the class as well as the module so the composition root can
    ask any provider which credential it needs without a mapping of its own."""

    DEFAULT_MODEL = DEFAULT_MODEL

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        api_key: str | None = None,
        temperature: float = DEFAULT_TEMPERATURE,
    ) -> None:
        if not model or not model.strip():
            raise ValueError("model must be a non-empty Gemini model identifier.")
        if temperature < 0:
            raise ValueError(f"temperature must not be negative; got {temperature}.")
        self._model = model
        self._api_key = api_key or key_from_config(API_KEY_ENV_VAR)
        self._temperature = temperature
        self._chat_model: BaseChatModel | None = None

    @property
    def name(self) -> str:
        """The registry name: ``gemini``."""
        return "gemini"

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def supports_tools(self) -> bool:
        """Every current Gemini chat model supports function calling.

        Declared rather than probed, matching
        :class:`~core.llm.openai_compatible.OpenAICompatibleProvider` and unlike
        :class:`~core.llm.ollama.OllamaProvider`, which can interrogate a local
        daemon for what it actually has.
        """
        return True

    @property
    def chat_model(self) -> BaseChatModel:
        """The LangChain chat model, built once and reused."""
        if self._chat_model is None:
            self.validate()
        assert self._chat_model is not None  # noqa: S101 - validate() guarantees it
        return self._chat_model

    def validate(self) -> None:
        """Check the key is present and build the client.

        Does **not** call the API. A key can be valid while a particular model
        is retired for that account, so a probe here would either cost a request
        on every startup or give false confidence -- and the retired-model case
        is reported accurately at call time by :mod:`core.llm.errors` instead.

        Raises:
            LLMUnavailableError: If no API key is configured.
        """
        if not self._api_key:
            raise LLMUnavailableError(
                f"No Gemini API key. Set {API_KEY_ENV_VAR} in your environment or .env "
                f"(get one at https://aistudio.google.com/apikey)."
            )
        if self._chat_model is None:
            self._chat_model = ChatGoogleGenerativeAI(
                model=self._model,
                google_api_key=self._api_key,
                temperature=self._temperature,
            )
