"""LLM providers: one interface over local and hosted text generation.

Importing this package registers every bundled provider under the ``llm``
category, so ``registry.get("llm", "ollama")`` resolves without the caller
importing the module that defines it.

Seven names ship (ADR-0009), and only two of them are real implementations:

* ``ollama`` -- local, keyless, the default, and the reason an untouched
  checkout costs nothing to run.
* ``gemini`` -- Google's API natively, the worked example that a new vendor is
  one class rather than a change to the pipeline.
* ``openai_compatible`` -- the OpenAI Chat Completions *wire protocol*, so one
  class covers every service speaking it. Needs an endpoint.
* ``openrouter`` and ``groq`` -- that same class with an endpoint and key
  variable bound to a name, because "switch providers by editing config" is only
  true if the config carries the endpoint.
* ``cerebras`` and ``nvidia_nim`` -- the same pattern again, for testing and
  evaluation rather than as production defaults. See
  :class:`~core.llm.presets.CerebrasProvider` /
  :class:`~core.llm.presets.NvidiaNimProvider`.

Adding Together AI, DeepInfra, Fireworks, vLLM or LocalAI is a preset in
:mod:`core.llm.presets`. Adding Anthropic is a class, like Gemini, because it
does not speak this protocol natively.

Failures are classified rather than merged (:mod:`core.llm.errors`): a spent
free quota is retryable elsewhere, a retired or paid-only model is not.
:class:`~core.llm.fallback.FallbackProvider` acts on exactly that distinction.
"""

from core.llm.base import DEFAULT_TEMPERATURE, LLMProvider, LLMUnavailableError
from core.llm.cache import CachingLLMProvider, JudgeCache
from core.llm.errors import (
    LLMModelUnavailableError,
    LLMRateLimitError,
    classify_provider_error,
    is_retryable,
)
from core.llm.fallback import FallbackProvider
from core.llm.gemini import GeminiProvider
from core.llm.ollama import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    OllamaProvider,
)
from core.llm.openai_compatible import (
    API_KEY_ENV_VAR,
    OPENAI_BASE_URL,
    OpenAICompatibleProvider,
)
from core.llm.presets import (
    CerebrasProvider,
    GroqProvider,
    NvidiaNimProvider,
    OpenRouterProvider,
)

__all__ = [
    "API_KEY_ENV_VAR",
    "DEFAULT_OLLAMA_BASE_URL",
    "DEFAULT_OLLAMA_MODEL",
    "DEFAULT_TEMPERATURE",
    "OPENAI_BASE_URL",
    "CachingLLMProvider",
    "CerebrasProvider",
    "FallbackProvider",
    "JudgeCache",
    "GeminiProvider",
    "GroqProvider",
    "LLMModelUnavailableError",
    "LLMProvider",
    "LLMRateLimitError",
    "LLMUnavailableError",
    "NvidiaNimProvider",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "OpenRouterProvider",
    "classify_provider_error",
    "is_retryable",
]
