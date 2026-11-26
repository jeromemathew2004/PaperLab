"""Unit tests for the Ollama provider.

No daemon runs here. ``core.llm.ollama.Client`` is the single seam these tests
replace, with a fake that records every call it receives -- which is what lets
them assert the two things that are invisible from a successful answer: that a
missing model produces an error naming the ``ollama pull`` that fixes it, and
that **nothing ever downloads a model**. Tests against a real daemon live in
``tests/integration/test_llm.py``.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_ollama import ChatOllama
from ollama import ResponseError, ShowResponse

from core import registry
from core.llm import ollama as ollama_module
from core.llm.base import LLMProvider, LLMUnavailableError
from core.llm.ollama import DEFAULT_OLLAMA_BASE_URL, DEFAULT_OLLAMA_MODEL, OllamaProvider


class FakeClient:
    """Stands in for ``ollama.Client``, as both the class and the instance.

    Calling it records the host and returns itself, so a test can inspect how
    the client was constructed as well as what was asked of it.
    """

    def __init__(
        self,
        capabilities: list[str] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.capabilities = capabilities
        self.error = error
        self.hosts: list[str | None] = []
        self.shown: list[str] = []
        self.pulled: list[str] = []

    def __call__(self, host: str | None = None, **kwargs: Any) -> FakeClient:
        self.hosts.append(host)
        return self

    def show(self, model: str) -> ShowResponse:
        self.shown.append(model)
        if self.error is not None:
            raise self.error
        return ShowResponse(model_info={}, capabilities=self.capabilities)

    def pull(self, model: str) -> None:  # pragma: no cover - asserted never called
        self.pulled.append(model)


def install(monkeypatch: pytest.MonkeyPatch, client: FakeClient) -> FakeClient:
    monkeypatch.setattr(ollama_module, "Client", client)
    return client


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    """A reachable daemon serving a tool-capable model."""
    return install(monkeypatch, FakeClient(["completion", "tools"]))


@pytest.fixture
def unreachable(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    """What ``ollama`` raises when nothing is listening."""
    return install(monkeypatch, FakeClient(error=ConnectionError("Failed to connect to Ollama.")))


class TestRegistration:
    def test_every_bundled_provider_is_registered(self) -> None:
        """Seven names, two real implementations: ``openrouter``, ``groq``,
        ``cerebras`` and ``nvidia_nim`` are all the compatible provider with an
        endpoint bound to them (ADR-0009)."""
        assert registry.available("llm") == [
            "cerebras",
            "gemini",
            "groq",
            "nvidia_nim",
            "ollama",
            "openai_compatible",
            "openrouter",
        ]

    def test_config_name_resolves_to_the_provider(self) -> None:
        assert registry.get("llm", "ollama") is OllamaProvider

    def test_registered_class_constructs_without_arguments(self) -> None:
        """The zero-config local path: an untouched checkout runs at no cost."""
        assert isinstance(registry.get("llm", "ollama")(), LLMProvider)

    def test_unknown_name_lists_the_valid_options(self) -> None:
        with pytest.raises(registry.RegistryError, match="openai_compatible"):
            registry.get("llm", "anthropic")


class TestIdentity:
    def test_name_is_the_registry_name(self) -> None:
        assert OllamaProvider().name == "ollama"

    def test_defaults_match_the_shipped_config(self) -> None:
        """configs/default.yaml pins these; a drift here is a silent config lie."""
        provider = OllamaProvider()
        assert provider.model_id == DEFAULT_OLLAMA_MODEL == "llama3.2:3b"
        assert provider.base_url == DEFAULT_OLLAMA_BASE_URL
        assert provider.temperature == 0.0

    def test_model_and_endpoint_are_configurable(self) -> None:
        provider = OllamaProvider("qwen3:1.7b", base_url="http://gpu-box:11434")
        assert provider.model_id == "qwen3:1.7b"
        assert provider.base_url == "http://gpu-box:11434"


def built_client(provider: OllamaProvider) -> ChatOllama:
    """The provider's chat model, narrowed to the class it promises to build."""
    chat_model = provider.chat_model
    assert isinstance(chat_model, ChatOllama)
    return chat_model


class TestChatModel:
    def test_configuration_reaches_the_chat_model(self) -> None:
        built = built_client(
            OllamaProvider("qwen3:1.7b", base_url="http://gpu:11434", temperature=0.3)
        )
        assert (built.model, built.base_url, built.temperature) == (
            "qwen3:1.7b",
            "http://gpu:11434",
            0.3,
        )

    def test_the_library_validator_is_left_off(self) -> None:
        """Validation is validate()'s job. Two checks would mean two different
        exception types for the same failure, one of them Pydantic-wrapped."""
        assert built_client(OllamaProvider()).validate_model_on_init is False

    def test_the_chat_model_is_built_once(self) -> None:
        provider = OllamaProvider()
        assert provider.chat_model is provider.chat_model

    def test_building_it_touches_no_daemon(self, unreachable: FakeClient) -> None:
        """The API process builds providers it may never call."""
        assert OllamaProvider().chat_model is not None
        assert unreachable.shown == []


class TestValidate:
    def test_a_reachable_daemon_with_the_model_passes(self, daemon: FakeClient) -> None:
        OllamaProvider().validate()
        assert daemon.shown == [DEFAULT_OLLAMA_MODEL]

    def test_the_configured_endpoint_is_the_one_contacted(self, daemon: FakeClient) -> None:
        OllamaProvider(base_url="http://gpu-box:11434").validate()
        assert daemon.hosts == ["http://gpu-box:11434"]

    def test_an_unreachable_daemon_says_how_to_start_it(self, unreachable: FakeClient) -> None:
        with pytest.raises(LLMUnavailableError, match="ollama serve") as caught:
            OllamaProvider().validate()
        assert "https://ollama.com/download" in str(caught.value)

    def test_a_missing_model_says_which_pull_command_fixes_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        install(monkeypatch, FakeClient(error=ResponseError("model not found", 404)))
        with pytest.raises(LLMUnavailableError, match="ollama pull qwen3:1.7b"):
            OllamaProvider("qwen3:1.7b").validate()

    def test_another_server_error_is_not_reported_as_a_missing_model(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Telling an operator to pull a model they already have wastes the one
        piece of information the error had."""
        install(monkeypatch, FakeClient(error=ResponseError("out of memory", 500)))
        with pytest.raises(LLMUnavailableError, match="out of memory") as caught:
            OllamaProvider().validate()
        assert "ollama pull" not in str(caught.value)

    def test_the_underlying_failure_is_kept_as_the_cause(self, unreachable: FakeClient) -> None:
        with pytest.raises(LLMUnavailableError) as caught:
            OllamaProvider().validate()
        assert isinstance(caught.value.__cause__, ConnectionError)


class TestNeverDownloads:
    def test_validating_a_present_model_pulls_nothing(self, daemon: FakeClient) -> None:
        OllamaProvider().validate()
        assert daemon.pulled == []

    def test_a_missing_model_is_an_error_rather_than_a_download(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A multi-gigabyte download inside a request is not a recovery."""
        client = install(monkeypatch, FakeClient(error=ResponseError("not found", 404)))
        with pytest.raises(LLMUnavailableError):
            OllamaProvider().validate()
        assert client.pulled == []


class TestSupportsTools:
    def test_true_when_the_model_reports_the_capability(self, daemon: FakeClient) -> None:
        assert OllamaProvider().supports_tools is True

    def test_false_when_it_does_not(self, monkeypatch: pytest.MonkeyPatch) -> None:
        install(monkeypatch, FakeClient(["completion"]))
        assert OllamaProvider().supports_tools is False

    def test_false_when_the_daemon_reports_no_capabilities(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An older daemon answers nothing here. Reading that as False routes the
        orchestrator down the structured-output path, which works everywhere."""
        install(monkeypatch, FakeClient(None))
        assert OllamaProvider().supports_tools is False

    def test_the_capability_is_probed_once(self, daemon: FakeClient) -> None:
        provider = OllamaProvider()
        assert [provider.supports_tools for _ in range(3)] == [True, True, True]
        assert len(daemon.shown) == 1

    def test_validate_leaves_nothing_to_re_probe(self, daemon: FakeClient) -> None:
        """validate() and supports_tools answer from the same round trip."""
        provider = OllamaProvider()
        provider.validate()
        assert provider.supports_tools is True
        assert len(daemon.shown) == 1

    def test_an_unusable_backend_has_no_capability_answer(self, unreachable: FakeClient) -> None:
        provider = OllamaProvider()
        with pytest.raises(LLMUnavailableError):
            _ = provider.supports_tools


class TestConstructorValidation:
    @pytest.mark.parametrize("model", ["", "   "])
    def test_blank_model_is_rejected(self, model: str) -> None:
        with pytest.raises(ValueError, match="model must be"):
            OllamaProvider(model)

    @pytest.mark.parametrize("base_url", ["", "   "])
    def test_blank_base_url_is_rejected(self, base_url: str) -> None:
        with pytest.raises(ValueError, match="base_url must be"):
            OllamaProvider(base_url=base_url)

    def test_negative_temperature_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="temperature must not be negative"):
            OllamaProvider(temperature=-0.1)
