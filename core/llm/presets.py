"""Named backends that are all one class with a different ``base_url``.

ADR-0009's claim is that targeting the OpenAI Chat Completions *wire protocol*
means one implementation covers every service speaking it. These presets are
that claim made usable: OpenRouter, Groq, Cerebras and NVIDIA NIM are all
:class:`~core.llm.openai_compatible.OpenAICompatibleProvider` with an endpoint
and a key variable bound to a registry name, and none adds a line of protocol
code. Cerebras and NIM are testing/evaluation backends rather than production
defaults -- see their class docstrings.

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

**Every default model here was checked by calling it**, not read off a blog
post -- with one stated exception. ``CerebrasProvider.DEFAULT_MODEL`` is
confirmed present in that account's catalogue but not confirmed callable: the
key available when it was chosen returned ``402 payment_required_error`` on
every model it lists. That gap is recorded on the class rather than papered
over with an untested default. Every model name here is a reference point for
evaluation, not a constant: ``AppSettings.llm_model`` overrides any of them,
and no other module names a model.
"""

from __future__ import annotations

from core.llm.openai_compatible import OpenAICompatibleProvider
from core.registry import register

__all__ = ["CerebrasProvider", "GroqProvider", "NvidiaNimProvider", "OpenRouterProvider"]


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


@register("llm", "cerebras")
class CerebrasProvider(OpenAICompatibleProvider):
    """Cerebras Cloud -- fast inference, for testing/evaluation only.

    Not a production default: unlike Ollama/Gemini/OpenRouter/Groq, no attempt
    is made here to keep this backend on a permanently-free path, and it is
    documented as such in ``.env.example``. It exists so the evaluation harness
    can add a backend to a comparison without writing a new provider class.

    Args:
        model: Any model Cerebras serves. Defaults to :data:`DEFAULT_MODEL`.
        api_key: ``None`` reads ``CEREBRAS_API_KEY``.
        **options: Forwarded to the base provider.
    """

    BASE_URL = "https://api.cerebras.ai/v1"
    API_KEY_ENV_VAR = "CEREBRAS_API_KEY"
    DEFAULT_MODEL = "gpt-oss-120b"
    """Confirmed present in ``GET /v1/models`` (alongside ``gemma-4-31b`` and
    ``zai-glm-4.7``, Cerebras's only other listed models at the time this was
    written), but **not** confirmed callable: every model on the key used to
    check this returned ``402 payment_required_error`` -- an account-level
    billing state, not a per-model one, since all three failed identically. That
    is exactly the failure :class:`~core.llm.errors.LLMModelUnavailableError`
    exists to report clearly rather than mask, and it will surface the same way
    here once someone actually calls this preset. Re-verify by calling it, the
    way every other default in this module was chosen, once a key with quota is
    available -- this one is unlike its siblings in not having cleared that bar.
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
        """The registry name: ``cerebras``."""
        return "cerebras"


@register("llm", "nvidia_nim")
class NvidiaNimProvider(OpenAICompatibleProvider):
    """NVIDIA NIM (build.nvidia.com) -- a large hosted catalogue, for testing/
    evaluation only.

    Same caveat as :class:`CerebrasProvider`: not the production default,
    documented as such in ``.env.example``.

    Args:
        model: Any model id NIM serves. Defaults to :data:`DEFAULT_MODEL`.
        api_key: ``None`` reads ``NVIDIA_NIM_API_KEY``.
        **options: Forwarded to the base provider.
    """

    BASE_URL = "https://integrate.api.nvidia.com/v1"
    API_KEY_ENV_VAR = "NVIDIA_NIM_API_KEY"
    DEFAULT_MODEL = "openai/gpt-oss-120b"
    """Verified callable on this account for both a plain completion and
    structured output -- the two things every call in this project actually
    needs (:mod:`core.llm.base`).

    Not the obvious pick by name. ``meta/llama-3.3-70b-instruct`` times out
    past 90s on every call tried against this account -- NIM's per-account
    entitlement for that function, not a transient blip, since it reproduced
    three times. ``mistralai/mistral-large-2-instruct`` fails immediately with
    ``404 Function ... Not found for account``, NIM's wording for "listed in the
    catalogue, not deployed to you." Both are configurable via ``LLM_MODEL`` if
    a different account has them provisioned; neither is safe as the default
    here.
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
        """The registry name: ``nvidia_nim``."""
        return "nvidia_nim"
