"""Any endpoint speaking the OpenAI Chat Completions protocol (ADR-0009).

Deliberately not an "OpenAI provider". It is written against the *wire protocol*
rather than a vendor, so one class serves OpenAI, OpenRouter, vLLM, LM Studio,
LocalAI, Together AI, Groq, Fireworks AI, DeepInfra, and any self-hosted
OpenAI-compatible server. They differ by ``base_url``, ``api_key`` and ``model``
-- three configuration values, not three classes. Per-vendor subclasses would be
near-identical files differing only in a default URL, which is the duplication
ADR-0008 exists to avoid.

The consequence worth stating: switching from a local model to a hosted one is a
config edit. No application code changes, and no code here knows which vendor is
on the other end.

**What this provider cannot check.** :meth:`OpenAICompatibleProvider.validate`
does not probe the endpoint, unlike :class:`~core.llm.ollama.OllamaProvider`,
which interrogates a daemon it knows the shape of. Compatible servers implement
varying subsets of the spec -- streaming, JSON mode, tool calling and even
``/models`` all differ -- so a probe would report failure for backends that work
and success for backends that only answer the one endpoint probed. ADR-0009
accepts this: the interface is honest about capability rather than pretending
parity. That is also why :attr:`~OpenAICompatibleProvider.supports_tools` is
declared here instead of discovered.
"""

from __future__ import annotations

from urllib.parse import urlparse

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from core.llm.base import DEFAULT_TEMPERATURE, LLMProvider, LLMUnavailableError
from core.llm.credentials import key_from_config as _key_from_config
from core.registry import register

__all__ = ["API_KEY_ENV_VAR", "OPENAI_BASE_URL", "OpenAICompatibleProvider"]

OPENAI_BASE_URL = "https://api.openai.com/v1"
"""OpenAI's own endpoint -- the default only because the protocol is named after
it. Nothing in this module treats it as privileged."""

API_KEY_ENV_VAR = "OPENAI_API_KEY"
"""Where the key is read from when one is not passed explicitly.

Environment only, never committed config (ADR-0009). The name is the protocol's
convention and is what every compatible client already looks for, whichever
vendor issued the key.
"""

_KEYLESS_PLACEHOLDER = "not-needed"
"""Sent when no key is configured at all.

Self-hosted servers (vLLM, LM Studio, LocalAI) authenticate nothing and accept
any bearer token, but the OpenAI client refuses to start without one. Without
this placeholder the most local, most free configuration of a provider designed
for local use would be the one that fails to construct.
"""


@register("llm", "openai_compatible")
class OpenAICompatibleProvider(LLMProvider):
    """Generates against any OpenAI Chat Completions endpoint.

    Args:
        model: The model identifier *as that endpoint names it* -- ``gpt-4o-mini``
            on OpenAI, ``meta-llama/llama-3.3-70b-instruct`` on OpenRouter, a
            local path on vLLM. There is no default, because a vendor-neutral
            provider has no vendor-neutral model to guess at.
        base_url: The endpoint's API root, including any version segment
            (``https://openrouter.ai/api/v1``).
        api_key: The credential. ``None`` reads :data:`API_KEY_ENV_VAR`, and
            falling through that yields a placeholder for servers that
            authenticate nothing. Never logged, and held by the client as a
            secret rather than a plain string.
        temperature: Sampling temperature; see
            :data:`~core.llm.base.DEFAULT_TEMPERATURE` for why it defaults to 0.
        supports_tools: Whether this endpoint and model implement tool calling.
            Defaults to ``True`` because tool calling is part of the protocol
            being targeted; set it ``False`` for a backend that omits it, and the
            orchestrator will route around tools rather than fail against a
            server that ignores the payload (ADR-0009, ADR-0010).

    Raises:
        ValueError: If ``model`` is blank, ``base_url`` is not an absolute
            ``http``/``https`` URL, or ``temperature`` is negative.
    """

    def __init__(
        self,
        model: str,
        *,
        base_url: str = OPENAI_BASE_URL,
        api_key: str | None = None,
        api_key_env_var: str = API_KEY_ENV_VAR,
        temperature: float = DEFAULT_TEMPERATURE,
        supports_tools: bool = True,
    ) -> None:
        if not model or not model.strip():
            raise ValueError("model must be a non-empty model identifier.")
        _validate_base_url(base_url)
        if temperature < 0:
            raise ValueError(f"temperature must not be negative; got {temperature}.")
        self._model = model
        self._base_url = base_url
        self._api_key_env_var = api_key_env_var
        self._api_key = api_key or _key_from_config(api_key_env_var) or _KEYLESS_PLACEHOLDER
        self._temperature = temperature
        self._supports_tools = supports_tools
        self._chat_model: BaseChatModel | None = None

    @property
    def api_key_env_var(self) -> str:
        """Which environment variable this backend's key comes from.

        Each service issues its own -- ``OPENROUTER_API_KEY``, ``GROQ_API_KEY``
        -- even though they all speak one protocol. Exposed so the composition
        root can report which providers are actually usable without hard-coding
        that mapping a second time.
        """
        return self._api_key_env_var

    @property
    def has_credentials(self) -> bool:
        """Whether a real key was found, as opposed to the keyless placeholder.

        A self-hosted endpoint legitimately has no key, so this is not the same
        question as "can this provider work" -- it is what lets a *hosted*
        preset be reported as unconfigured rather than failing at first use.
        """
        return self._api_key != _KEYLESS_PLACEHOLDER

    @property
    def name(self) -> str:
        """The registry name: ``openai_compatible``."""
        return "openai_compatible"

    @property
    def model_id(self) -> str:
        """The model identifier as the configured endpoint names it."""
        return self._model

    @property
    def base_url(self) -> str:
        """The endpoint this provider talks to.

        Half of this provider's identity: the same ``model_id`` served by two
        endpoints is two different backends, which is what the evaluation config
        hash has to distinguish (ADR-0009).
        """
        return self._base_url

    @property
    def temperature(self) -> float:
        """The sampling temperature every call uses."""
        return self._temperature

    @property
    def supports_tools(self) -> bool:
        """Whether this endpoint was declared tool-capable. See the class docstring."""
        return self._supports_tools

    @property
    def chat_model(self) -> BaseChatModel:
        """The ``ChatOpenAI`` this provider generates through, built once."""
        if self._chat_model is None:
            self._chat_model = ChatOpenAI(
                model=self._model,
                base_url=self._base_url,
                api_key=self._api_key,  # type: ignore[arg-type]
                temperature=self._temperature,
            )
        return self._chat_model

    def validate(self) -> None:
        """Build the client, failing with an actionable error if it cannot start.

        This confirms the configuration is coherent enough to construct a client
        -- it does **not** confirm the endpoint exists, answers, or serves
        ``model_id``. See the module docstring for why no portable probe of an
        arbitrary compatible server is possible.

        Raises:
            LLMUnavailableError: If a client cannot be constructed for this
                configuration.
        """
        try:
            _ = self.chat_model
        except Exception as error:
            raise LLMUnavailableError(
                f"Cannot build an OpenAI-compatible client for {self._model!r} at "
                f"{self._base_url}: {error}. Check the base_url, and set "
                f"{API_KEY_ENV_VAR} if the endpoint requires a key."
            ) from error


def _validate_base_url(base_url: str) -> None:
    """Reject a URL the client would only fail on much later.

    A missing scheme (``openrouter.ai/api/v1``) is the common config typo, and
    left alone it surfaces as an obscure transport error on a user's first
    question rather than at startup.

    Raises:
        ValueError: If ``base_url`` is not an absolute ``http``/``https`` URL.
    """
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            f"base_url must be an absolute http(s) URL; got {base_url!r}. "
            "Include the scheme and any version segment, e.g. "
            "https://openrouter.ai/api/v1."
        )
