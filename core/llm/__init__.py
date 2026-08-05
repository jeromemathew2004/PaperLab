"""LLM providers: one interface over local and hosted text generation.

Importing this package registers every bundled provider under the ``llm``
category, so ``registry.get("llm", "ollama")`` resolves without the caller
importing the module that defines it.
"""

from core.llm.base import DEFAULT_TEMPERATURE, LLMProvider, LLMUnavailableError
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

__all__ = [
    "API_KEY_ENV_VAR",
    "DEFAULT_OLLAMA_BASE_URL",
    "DEFAULT_OLLAMA_MODEL",
    "DEFAULT_TEMPERATURE",
    "OPENAI_BASE_URL",
    "LLMProvider",
    "LLMUnavailableError",
    "OllamaProvider",
    "OpenAICompatibleProvider",
]
