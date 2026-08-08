"""Unit tests for the judge-response cache (``PRD.md`` §9).

No model runs here -- the wrapped provider is scripted, so what these pin is
the cache's own logic: identical (prompt, model, config) triples hit, a
change to any one of the three misses, and ``bypass`` skips the cache in
both directions (no read, no write) without disturbing normal behaviour for
every other caller.
"""

from __future__ import annotations

from pydantic import BaseModel

from core.llm.cache import CachingLLMProvider, JudgeCache, cache_key
from tests.unit.agents.stubs import ScriptedProvider


class Grade(BaseModel):
    value: int


class OtherSchema(BaseModel):
    other: str = "x"


class TestCacheKey:
    def test_identical_inputs_produce_the_same_key(self) -> None:
        key_a = cache_key(prompt="p", model_id="m", config={"a": 1})
        key_b = cache_key(prompt="p", model_id="m", config={"a": 1})

        assert key_a == key_b

    def test_a_different_prompt_changes_the_key(self) -> None:
        assert cache_key(prompt="p1", model_id="m", config={}) != cache_key(
            prompt="p2", model_id="m", config={}
        )

    def test_a_different_model_id_changes_the_key(self) -> None:
        assert cache_key(prompt="p", model_id="m1", config={}) != cache_key(
            prompt="p", model_id="m2", config={}
        )

    def test_a_different_config_changes_the_key(self) -> None:
        assert cache_key(prompt="p", model_id="m", config={"a": 1}) != cache_key(
            prompt="p", model_id="m", config={"a": 2}
        )

    def test_config_key_order_does_not_matter(self) -> None:
        """The config is serialised sorted, so an equivalent dict built in a
        different order (a real risk -- pipeline_config is assembled from
        several optional fields) still hits."""
        key_a = cache_key(prompt="p", model_id="m", config={"a": 1, "b": 2})
        key_b = cache_key(prompt="p", model_id="m", config={"b": 2, "a": 1})

        assert key_a == key_b


class TestCachingLLMProvider:
    def test_a_second_identical_call_does_not_reach_the_inner_provider(self) -> None:
        inner = ScriptedProvider(structured_responses=[Grade(value=1)])
        cached = CachingLLMProvider(inner, JudgeCache(), config={})

        first = cached.structured("prompt", Grade)
        second = cached.structured("prompt", Grade)

        assert first == second == Grade(value=1)
        assert len(inner.structured_calls) == 1, "the second call must be a cache hit"

    def test_a_different_prompt_calls_the_inner_provider_again(self) -> None:
        inner = ScriptedProvider(structured_responses=[Grade(value=1), Grade(value=2)])
        cached = CachingLLMProvider(inner, JudgeCache(), config={})

        cached.structured("prompt one", Grade)
        cached.structured("prompt two", Grade)

        assert len(inner.structured_calls) == 2

    def test_a_different_config_calls_the_inner_provider_again(self) -> None:
        """Two experiments that happen to render an identical prompt must not
        share a judgement -- config is part of the key precisely so a change
        the prompt text alone would not reveal still invalidates the cache."""
        inner = ScriptedProvider(structured_responses=[Grade(value=1), Grade(value=2)])
        cache = JudgeCache()

        CachingLLMProvider(inner, cache, config={"pipeline": "linear"}).structured(
            "same prompt", Grade
        )
        CachingLLMProvider(inner, cache, config={"pipeline": "agentic"}).structured(
            "same prompt", Grade
        )

        assert len(inner.structured_calls) == 2

    def test_bypass_never_reads_the_cache(self) -> None:
        inner = ScriptedProvider(structured_responses=[Grade(value=1), Grade(value=2)])
        cache = JudgeCache()

        CachingLLMProvider(inner, cache, config={}).structured("prompt", Grade)
        second = CachingLLMProvider(inner, cache, config={}, bypass=True).structured(
            "prompt", Grade
        )

        assert second == Grade(value=2), "bypass must call the inner provider, not hit the cache"
        assert len(inner.structured_calls) == 2

    def test_bypass_never_writes_the_cache(self) -> None:
        inner = ScriptedProvider(structured_responses=[Grade(value=1), Grade(value=2)])
        cache = JudgeCache()

        CachingLLMProvider(inner, cache, config={}, bypass=True).structured("prompt", Grade)
        second = CachingLLMProvider(inner, cache, config={}).structured("prompt", Grade)

        assert second == Grade(value=2), "the bypassed call must not have populated the cache"
        assert len(inner.structured_calls) == 2

    def test_a_stored_entry_for_a_different_schema_is_not_returned(self) -> None:
        """Same triple, different expected shape -- a defensive check, since a
        wrong-schema hit would otherwise be returned silently. The cache is
        seeded directly (not through a real call), so the scripted queue only
        needs the response the fallthrough real call should produce."""
        inner = ScriptedProvider(structured_responses=[Grade(value=7)])
        cache = JudgeCache()
        key = cache_key(prompt="\x00prompt", model_id=inner.model_id, config={})
        cache.set(key, OtherSchema())

        result = CachingLLMProvider(inner, cache, config={}).structured("prompt", Grade)

        assert result == Grade(value=7)

    def test_delegates_identity_and_capability_properties(self) -> None:
        inner = ScriptedProvider()
        cached = CachingLLMProvider(inner, JudgeCache(), config={})

        assert cached.name == inner.name
        assert cached.model_id == inner.model_id
        assert cached.supports_tools == inner.supports_tools

    def test_delegates_complete(self) -> None:
        inner = ScriptedProvider(completions=["an answer"])
        cached = CachingLLMProvider(inner, JudgeCache(), config={})

        assert cached.complete("prompt") == "an answer"

    def test_delegates_validate(self) -> None:
        inner = ScriptedProvider()
        cached = CachingLLMProvider(inner, JudgeCache(), config={})

        cached.validate()  # must not raise
