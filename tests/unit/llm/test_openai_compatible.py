"""Unit tests for the OpenAI-compatible provider.

Nothing here calls an endpoint -- which is also the point of the last class in
this file. Building a client is offline, so these tests assert on the client
this project constructs: that ``base_url``/``api_key``/``model`` land where the
protocol expects them, that a key is resolved without ever being exposed, and
that a typo'd ``base_url`` fails at construction rather than on a user's first
question.
"""

from __future__ import annotations

import pytest
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from core import registry
from core.llm.openai_compatible import (
    API_KEY_ENV_VAR,
    OPENAI_BASE_URL,
    OpenAICompatibleProvider,
)

OPENROUTER = "https://openrouter.ai/api/v1"
MODEL = "meta-llama/llama-3.3-70b-instruct"


@pytest.fixture(autouse=True)
def no_ambient_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's real key out of the assertions."""
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)


def provider(**kwargs: object) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(MODEL, **kwargs)  # type: ignore[arg-type]


def built_client(**kwargs: object) -> ChatOpenAI:
    """The provider's chat model, narrowed to the class it promises to build."""
    chat_model = provider(**kwargs).chat_model
    assert isinstance(chat_model, ChatOpenAI)
    return chat_model


def resolved_key(**kwargs: object) -> str:
    """The credential the client ended up holding, as a secret rather than a str."""
    api_key = built_client(**kwargs).openai_api_key
    assert isinstance(api_key, SecretStr)
    return api_key.get_secret_value()


class TestRegistration:
    def test_config_name_resolves_to_the_provider(self) -> None:
        assert registry.get("llm", "openai_compatible") is OpenAICompatibleProvider


class TestIdentity:
    def test_name_is_the_registry_name(self) -> None:
        assert provider().name == "openai_compatible"

    def test_model_id_is_whatever_the_endpoint_calls_it(self) -> None:
        """No normalization: the string is the endpoint's own identifier."""
        assert provider().model_id == MODEL

    def test_base_url_defaults_to_openai(self) -> None:
        assert provider().base_url == OPENAI_BASE_URL

    def test_base_url_is_part_of_the_identity(self) -> None:
        """The same model id on two endpoints is two backends, and the
        evaluation config hash has to tell them apart (ADR-0009)."""
        assert provider(base_url=OPENROUTER).base_url == OPENROUTER

    def test_temperature_defaults_to_zero(self) -> None:
        assert provider().temperature == 0.0


class TestChatModel:
    def test_configuration_reaches_the_client(self) -> None:
        built = built_client(base_url=OPENROUTER, temperature=0.7)
        assert (built.model_name, built.openai_api_base, built.temperature) == (
            MODEL,
            OPENROUTER,
            0.7,
        )

    def test_the_chat_model_is_built_once(self) -> None:
        instance = provider()
        assert instance.chat_model is instance.chat_model


class TestApiKey:
    def test_an_explicit_key_is_used(self) -> None:
        assert resolved_key(api_key="sk-explicit") == "sk-explicit"

    def test_the_environment_supplies_it_otherwise(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """ADR-0009: keys come from the environment, never committed config."""
        monkeypatch.setenv(API_KEY_ENV_VAR, "sk-from-env")
        assert resolved_key() == "sk-from-env"

    def test_an_explicit_key_wins_over_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(API_KEY_ENV_VAR, "sk-from-env")
        assert resolved_key(api_key="sk-explicit") == "sk-explicit"

    def test_a_keyless_endpoint_still_builds(self) -> None:
        """vLLM, LM Studio and LocalAI authenticate nothing, but the client
        refuses to start without a token. The most local configuration of a
        provider built for local use must not be the one that cannot construct."""
        assert resolved_key(base_url="http://localhost:8000/v1") != ""

    def test_the_key_is_not_exposed_on_the_provider(self) -> None:
        """It is a secret held by the client, not a readable attribute."""
        assert not hasattr(provider(api_key="sk-explicit"), "api_key")


class TestSupportsTools:
    def test_defaults_to_true(self) -> None:
        """Tool calling is part of the protocol being targeted."""
        assert provider().supports_tools is True

    def test_can_be_declared_false_for_a_partial_backend(self) -> None:
        """So the orchestrator routes around tools instead of failing against a
        server that silently ignores the payload."""
        assert provider(supports_tools=False).supports_tools is False


class TestConstructorValidation:
    @pytest.mark.parametrize("model", ["", "   "])
    def test_blank_model_is_rejected(self, model: str) -> None:
        """There is no vendor-neutral model to default to."""
        with pytest.raises(ValueError, match="model must be"):
            OpenAICompatibleProvider(model)

    @pytest.mark.parametrize(
        "base_url",
        ["openrouter.ai/api/v1", "", "   ", "ftp://example.com", "https://"],
    )
    def test_a_url_the_client_could_not_use_is_rejected(self, base_url: str) -> None:
        """A missing scheme is the common config typo; left alone it surfaces as
        a transport error mid-question rather than at startup."""
        with pytest.raises(ValueError, match="absolute http"):
            provider(base_url=base_url)

    def test_negative_temperature_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="temperature must not be negative"):
            provider(temperature=-0.1)


class TestValidate:
    def test_a_coherent_configuration_passes(self) -> None:
        provider(base_url=OPENROUTER, api_key="sk-test").validate()

    def test_it_does_not_confirm_the_endpoint_exists(self) -> None:
        """The documented limit of this provider, pinned so it is a decision
        rather than a surprise: compatible servers implement varying subsets of
        the spec, so no portable probe exists (ADR-0009). Validation here means
        'the configuration can build a client', and nothing more."""
        provider(base_url="https://nothing-is-listening.invalid/v1").validate()
