"""Where provider API keys come from, read through the same edge as everything else.

Each provider already falls back to ``os.environ`` on its own, which is right for
using one standalone. It is *not* enough for this project, because every other
setting is read from the environment **and ``.env``** by pydantic-settings, and a
key written into ``.env`` alongside ``DATABASE_URL`` is invisible to a bare
``os.environ.get``. That mismatch is not hypothetical -- it is exactly the class
of defect that made ``DATABASE_URL`` silently fall back to a default password,
and it would have made this whole provider layer unusable for anyone who
configured it the documented way.

So the composition root resolves keys here and passes them to providers
explicitly. Providers keep their own environment fallback, so nothing about
using one directly changes.

Keys are never logged, never returned by an API endpoint, and never written to
config that is committed -- only their *presence* is reported, by
:func:`~core.services.configured_providers`.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["ProviderCredentials", "key_from_config"]


class ProviderCredentials(BaseSettings):
    """The API keys the bundled hosted providers look for.

    Named after each service's conventional variable rather than a scheme of our
    own, so a key copied from a provider's dashboard lands under the name their
    documentation tells you to use.
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", env_file=".env")

    gemini_api_key: str | None = Field(default=None, description="Google AI Studio key.")
    openrouter_api_key: str | None = Field(default=None, description="OpenRouter key.")
    groq_api_key: str | None = Field(default=None, description="Groq key.")
    cerebras_api_key: str | None = Field(default=None, description="Cerebras Cloud key.")
    nvidia_nim_api_key: str | None = Field(
        default=None, description="NVIDIA NIM (build.nvidia.com) key."
    )
    openai_api_key: str | None = Field(
        default=None,
        description="OpenAI key, and the fallback for a generic openai_compatible "
        "endpoint that does not declare its own variable.",
    )

    def for_env_var(self, env_var: str) -> str | None:
        """Return the key a provider declares it needs, or ``None``.

        Args:
            env_var: The provider's ``API_KEY_ENV_VAR``, e.g. ``GROQ_API_KEY``.

        Returns:
            The configured value, or ``None`` if unset. Looked up by the
            variable name the provider itself declares, so adding a preset needs
            no change here beyond a field.
        """
        return getattr(self, env_var.lower(), None)


def key_from_config(env_var: str) -> str | None:
    """Read one provider key from the environment or ``.env``.

    The fallback every provider uses when no key is passed explicitly. Reading
    ``os.environ`` alone -- which is what these providers did originally --
    misses a key written into ``.env``, where this project documents every other
    setting. Constructing a provider directly then failed with "Invalid API Key"
    against a file that plainly contained one.

    Args:
        env_var: The variable the provider declares, e.g. ``GROQ_API_KEY``.

    Returns:
        The key, or ``None``. Built fresh each call rather than cached: a key is
        small, this runs once per provider construction, and a cached credential
        is one that cannot be rotated without a restart.
    """
    return ProviderCredentials().for_env_var(env_var)
