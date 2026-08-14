"""Unit tests for the light/heavy provider split in the composition root.

The split exists because measurement said a 3B local model grades retrieved
passages exactly as well as a cloud model (3/3 on labelled cases) while writing
a visibly worse cited answer (1 citation against 5) and misrouting intent (6/8).
Grading is up to nine of the ~13 model calls a question makes, so putting *that*
on the local tier is where nearly all of the cloud spend is avoided.

None of that saving is visible from a passing answer, and getting it backwards
-- grading on the cloud tier, synthesis on the local one -- would be both more
expensive and worse, while still returning a plausible answer. So these tests
assert the wiring itself: which tier each agent actually holds.

Providers are constructed, not called. ``OllamaProvider`` and the hosted presets
are all offline to build by design, which is what lets the composition root be
tested without a daemon, a key, or a network.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core import services
from core.agents.pipeline import AgenticPipeline
from core.llm.fallback import FallbackProvider
from core.llm.ollama import DEFAULT_OLLAMA_BASE_URL
from core.retrieval.bm25 import BM25Retriever
from core.services import AppSettings, build_heavy_provider, build_pipeline, build_provider


class StubLexicalIndex:
    """Hands back a BM25 retriever without touching PostgreSQL."""

    def retriever(self) -> BM25Retriever:
        return BM25Retriever(())


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's own keys out of the assertions, and PostgreSQL out of
    the review-crew wiring test."""
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(name, "test-key-not-used")
    monkeypatch.setattr(services, "lexical_index", lambda: StubLexicalIndex())


def settings(tmp_path: Path, **overrides: object) -> AppSettings:
    return AppSettings(chroma_dir=tmp_path / "chroma", **overrides)  # type: ignore[arg-type]


class TestUnconfiguredHeavyTierChangesNothing:
    """One provider serving everything is the previous behaviour and stays the
    default: a checkout with no key must still answer."""

    def test_heavy_falls_back_to_the_single_configured_provider(self, tmp_path: Path) -> None:
        resolved = settings(tmp_path)

        assert build_heavy_provider(resolved).name == build_provider(resolved).name == "ollama"

    def test_both_tiers_agree_on_the_model(self, tmp_path: Path) -> None:
        resolved = settings(tmp_path, llm_model="qwen3:1.7b")

        assert build_heavy_provider(resolved).model_id == "qwen3:1.7b"

    def test_every_agent_shares_one_provider(self, tmp_path: Path) -> None:
        pipeline = build_pipeline(settings(tmp_path, pipeline="agentic"))
        assert isinstance(pipeline, AgenticPipeline)
        orchestrator = pipeline._orchestrator

        assert orchestrator._retrieval._provider is orchestrator._provider


class TestConfiguredHeavyTier:
    def test_the_two_tiers_are_different_backends(self, tmp_path: Path) -> None:
        resolved = settings(tmp_path, llm_heavy_provider="groq")

        assert build_provider(resolved).name == "ollama"
        assert build_heavy_provider(resolved).name == "groq"

    def test_the_heavy_model_is_configurable_independently(self, tmp_path: Path) -> None:
        resolved = settings(
            tmp_path, llm_heavy_provider="groq", llm_heavy_model="openai/gpt-oss-20b"
        )

        assert build_heavy_provider(resolved).model_id == "openai/gpt-oss-20b"

    def test_an_unset_heavy_model_uses_that_provider_own_default(self, tmp_path: Path) -> None:
        """The light tier's model id is meaningless to a different backend --
        pinning it across tiers is how a chain requests a model the other service
        has never heard of."""
        resolved = settings(tmp_path, llm_heavy_provider="groq", llm_model="llama3.2:3b")

        assert build_heavy_provider(resolved).model_id == "openai/gpt-oss-120b"

    def test_an_unknown_heavy_provider_is_reported_against_the_registry(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(services.RegistryError, match="openai_compatible"):
            build_heavy_provider(settings(tmp_path, llm_heavy_provider="anthropic"))


class TestAgenticWiring:
    """Which tier each agent holds. Getting this backwards costs more and
    answers worse, while still returning something plausible."""

    @pytest.fixture
    def orchestrator(self, tmp_path: Path):  # type: ignore[no-untyped-def]
        pipeline = build_pipeline(settings(tmp_path, pipeline="agentic", llm_heavy_provider="groq"))
        assert isinstance(pipeline, AgenticPipeline)
        return pipeline._orchestrator

    def test_retrieval_grading_stays_local(self, orchestrator) -> None:  # type: ignore[no-untyped-def]
        """Up to nine calls a question, and measured equal to cloud."""
        assert orchestrator._retrieval._provider.name == "ollama"

    def test_planning_escalates(self, orchestrator) -> None:  # type: ignore[no-untyped-def]
        assert orchestrator._provider.name == "groq"

    def test_synthesis_escalates(self, orchestrator) -> None:  # type: ignore[no-untyped-def]
        """The 3B answer was 164 characters carrying one citation."""
        assert orchestrator._synthesis._provider.name == "groq"

    def test_critique_escalates(self, orchestrator) -> None:  # type: ignore[no-untyped-def]
        assert orchestrator._critique is not None
        assert orchestrator._critique._provider.name == "groq"


class TestOllamaBaseUrl:
    """Where the daemon is reached is configurable -- a container's own
    localhost is never the host's, so a Dockerized deployment must be able to
    point this elsewhere (docker-compose.yml sets it to reach the host)."""

    def test_defaults_to_the_provider_own_default(self, tmp_path: Path) -> None:
        provider = build_provider(settings(tmp_path))

        assert provider.base_url == DEFAULT_OLLAMA_BASE_URL  # type: ignore[attr-defined]

    def test_is_overridable(self, tmp_path: Path) -> None:
        resolved = settings(tmp_path, ollama_base_url="http://host.docker.internal:11434")

        provider = build_provider(resolved)

        assert provider.base_url == "http://host.docker.internal:11434"  # type: ignore[attr-defined]


class TestLinearWiring:
    def test_the_one_call_is_the_cited_answer_so_it_escalates(self, tmp_path: Path) -> None:
        pipeline = build_pipeline(settings(tmp_path, llm_heavy_provider="groq"))

        assert pipeline._provider.name == "groq"  # type: ignore[attr-defined]


class TestReviewCrewWiring:
    def test_retrieval_stays_local_while_synthesis_escalates(self, tmp_path: Path) -> None:
        crew = services.build_review_crew(settings(tmp_path, llm_heavy_provider="groq"))

        assert crew._retrieval._provider.name == "ollama"
        assert crew._provider.name == "groq"


class TestComparisonCrewWiring:
    def test_retrieval_stays_local_while_synthesis_escalates(self, tmp_path: Path) -> None:
        crew = services.build_comparison_crew(settings(tmp_path, llm_heavy_provider="groq"))

        assert crew._retrieval._provider.name == "ollama"
        assert crew._provider.name == "groq"


class TestFallbacksApplyToBothTiers:
    def test_the_heavy_tier_is_also_wrapped(self, tmp_path: Path) -> None:
        """A heavy tier without a chain would be the one call that dies on a
        rate limit -- and it is the call the answer depends on."""
        resolved = settings(tmp_path, llm_heavy_provider="groq", llm_fallbacks=["ollama"])

        assert isinstance(build_heavy_provider(resolved), FallbackProvider)

    def test_an_unchained_heavy_tier_is_returned_bare(self, tmp_path: Path) -> None:
        resolved = settings(tmp_path, llm_heavy_provider="groq")

        assert not isinstance(build_heavy_provider(resolved), FallbackProvider)
