"""Named backends that are all one class with a different ``base_url``.

ADR-0009's claim is that targeting the OpenAI Chat Completions *wire protocol*
means one implementation covers every service speaking it. These presets are
that claim made usable: OpenRouter and Groq are
:class:`~core.llm.openai_compatible.OpenAICompatibleProvider` with an endpoint
and a key variable bound to a registry name, and neither adds a line of protocol
code.

**Why presets exist at all, given the generic provider already worked.** It
did not, from *configuration*. ``build_provider`` constructed
``OpenAICompatibleProvider(model)`` and passed no ``base_url``, so every
config-driven run reached ``api.openai.com`` whatever the user intended.
Reaching OpenRouter required writing Python. A name that carries its own
endpoint is what makes "switch providers by editing config" true rather than
aspirational.

This is the same pattern the embedders use: ``BgeSmallEmbedder`` binds a
checkpoint to the config name ``bge-small`` without reimplementing
``SentenceTransformerEmbedder``.

**Adding another is one subclass.** Together AI, DeepInfra, Fireworks, a
self-hosted vLLM or LocalAI: set ``BASE_URL``, ``API_KEY_ENV_VAR`` and
``DEFAULT_MODEL``, register a name. Anthropic and Gemini need real classes
because they do not speak this protocol natively -- see
:mod:`core.llm.gemini` for the worked example.

**Every default model here is free-tier and was verified callable**, not read
off a blog post. They are reference points for evaluation, not constants:
``AppSettings.llm_model`` overrides any of them, and no other module names a
model.
"""

from __future__ import annotations

from core.llm.openai_compatible import OpenAICompatibleProvider
from core.registry import register

__all__ = ["GroqProvider", "OpenRouterProvider"]


@register("llm", "openrouter")
class OpenRouterProvider(OpenAICompatibleProvider):
    """OpenRouter -- one key, several hundred models, a free tier among them.

    Args:
        model: Any OpenRouter model id. Defaults to :data:`DEFAULT_MODEL`.
        api_key: ``None`` reads ``OPENROUTER_API_KEY``.
        **options: Forwarded to
            :class:`~core.llm.openai_compatible.OpenAICompatibleProvider`.
    """

    BASE_URL = "https://openrouter.ai/api/v1"
    API_KEY_ENV_VAR = "OPENROUTER_API_KEY"
    DEFAULT_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"
    """A 550B model with a 1M context on OpenRouter's free tier.

    The ``:free`` suffix is load-bearing -- it is how OpenRouter names the
    zero-cost variant, and the same model without it bills. Verified as free by
    reading ``/api/v1/models`` (prompt and completion both priced 0) rather than
    trusting the suffix, and verified callable with this key.
    """

    def __init__(self, model: str = DEFAULT_MODEL, **options: object) -> None:
        super().__init__(
            model,
            base_url=self.BASE_URL,
            api_key_env_var=self.API_KEY_ENV_VAR,
            **options,  # type: ignore[arg-type]
        )

    @property
    def name(self) -> str:
        """The registry name: ``openrouter``."""
        return "openrouter"


@register("llm", "groq")
class GroqProvider(OpenAICompatibleProvider):
    """Groq -- a narrow model list served very fast, with a free developer tier.

    Args:
        model: Any model Groq serves. Defaults to :data:`DEFAULT_MODEL`.
        api_key: ``None`` reads ``GROQ_API_KEY``.
        **options: Forwarded to the base provider.
    """

    BASE_URL = "https://api.groq.com/openai/v1"
    API_KEY_ENV_VAR = "GROQ_API_KEY"
    DEFAULT_MODEL = "openai/gpt-oss-120b"
    """A 120B model on Groq's free developer tier that supports structured output.

    Chosen by listing ``/openai/v1/models`` with a real key and then *calling*
    the candidates, rather than assuming a name. That mattered:
    ``llama-3.3-70b-versatile`` is the obvious pick by size and reputation, and
    it answers plain completions perfectly -- but it rejects the ``json_schema``
    response format with a 400, as does ``qwen/qwen3.6-27b``.

    Structured output is not optional here. The supervisor's intent routing, the
    retrieval agent's grade and the review synthesiser all depend on it
    (ADR-0007), so a default that cannot do it would leave every agentic path
    broken on this backend while simple question answering looked fine.

    Groq's roster turns over. A model that disappears surfaces as
    :class:`~core.llm.errors.LLMModelUnavailableError` -- a clear failure, never
    a silent substitution.
    """

    def __init__(self, model: str = DEFAULT_MODEL, **options: object) -> None:
        super().__init__(
            model,
            base_url=self.BASE_URL,
            api_key_env_var=self.API_KEY_ENV_VAR,
            **options,  # type: ignore[arg-type]
        )

    @property
    def name(self) -> str:
        """The registry name: ``groq``."""
        return "groq"
