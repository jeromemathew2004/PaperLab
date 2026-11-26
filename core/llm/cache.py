"""A semantic cache for LLM judge responses (``PRD.md`` §9's Evaluation
Reproducibility requirement).

Keyed by ``(prompt hash, model id, config hash)`` exactly as specified: two
identical judge calls under an unchanged pipeline configuration return the
same judgement without paying for it twice. What that key alone cannot
express is repeat independence -- Days 20-21's mean +/- std over >= 3
repeated runs (:func:`~core.evaluation.experiment.run_generation_experiment`)
needs each repeat to be a genuinely fresh call, or every repeat past the
first would just replay the first's cached answer and std would always read
zero. Rather than smuggling a repeat index into the key -- which would turn
every repeat into its own permanent entry, and a later full re-run into
all-new work regardless -- :class:`CachingLLMProvider` takes a ``bypass``
flag: a caller sets it for a call that must not touch the cache, and leaves
it unset for one that should behave like a normal semantic cache. The
generation experiment runner uses this by caching only its first repeat and
always bypassing the rest, so a rerun of an unchanged experiment gets one
free repeat and the other ``repeats - 1`` stay genuinely independent
measurements -- the cache itself never has to know what a "repeat" is.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from typing import TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel

from core.llm.base import LLMProvider

__all__ = ["CachingLLMProvider", "JudgeCache", "cache_key"]

SchemaT = TypeVar("SchemaT", bound=BaseModel)


def cache_key(*, prompt: str, model_id: str, config: object) -> str:
    """A stable key for one ``(prompt, model, config)`` triple."""
    config_json = json.dumps(config, sort_keys=True, default=str)
    payload = f"{prompt}\x00{model_id}\x00{config_json}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class JudgeCache:
    """An in-process cache of judge responses. One instance serves a whole process.

    Not backed by Redis or a database -- a worker scores one experiment at a
    time, and an in-process dict already outlives that. See the module
    docstring for the reasoning that keeps this v1's whole scope.
    """

    def __init__(self) -> None:
        self._entries: dict[str, BaseModel] = {}

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: str) -> BaseModel | None:
        return self._entries.get(key)

    def set(self, key: str, value: BaseModel) -> None:
        self._entries[key] = value


class CachingLLMProvider(LLMProvider):
    """Wraps a provider so its ``structured()`` calls go through a shared cache.

    Only ``structured()`` is cached -- every judge call in this codebase
    (:mod:`core.evaluation.generation`) goes through it, and ``PRD.md`` §9
    scopes the requirement to "judge responses" specifically.
    ``complete()``/``stream()`` and every other member delegate straight to
    the wrapped provider.

    Args:
        inner: The real provider to call on a miss.
        cache: Shared cache -- construct one per process
            (:func:`~core.services.judge_cache`), not one per call.
        config: Whatever should be able to invalidate a cached entry by
            differing -- typically the ``pipeline_config`` an experiment was
            run under.
        bypass: ``True`` skips the cache entirely: no read, no write. See the
            module docstring for why a benchmark's repeated runs need this.
    """

    def __init__(
        self,
        inner: LLMProvider,
        cache: JudgeCache,
        *,
        config: object,
        bypass: bool = False,
    ) -> None:
        self._inner = inner
        self._cache = cache
        self._config = config
        self._bypass = bypass

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def supports_tools(self) -> bool:
        return self._inner.supports_tools

    @property
    def chat_model(self) -> BaseChatModel:
        return self._inner.chat_model

    def validate(self) -> None:
        self._inner.validate()

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        """Uncached -- ``PRD.md`` §9 scopes caching to judge (structured) calls."""
        return self._inner.complete(prompt, system=system)

    def stream(self, prompt: str, *, system: str | None = None) -> Iterator[str]:
        """Uncached, for the same reason as :meth:`complete`."""
        return self._inner.stream(prompt, system=system)

    def structured(
        self,
        prompt: str,
        schema: type[SchemaT],
        *,
        system: str | None = None,
    ) -> SchemaT:
        """See :meth:`~core.llm.base.LLMProvider.structured`. Cached unless ``bypass``."""
        if self._bypass:
            return self._inner.structured(prompt, schema, system=system)

        key = cache_key(
            prompt=f"{system or ''}\x00{prompt}",
            model_id=self._inner.model_id,
            config=self._config,
        )
        cached = self._cache.get(key)
        if isinstance(cached, schema):
            return cached
        result = self._inner.structured(prompt, schema, system=system)
        self._cache.set(key, result)
        return result
