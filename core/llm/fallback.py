"""An ordered chain of backends, so a spent free quota does not end a run.

Free tiers are the point of this project's default configuration and they run
out mid-run: an evaluation over a benchmark set makes hundreds of calls, and the
one that trips a limit is rarely the last. Restarting the whole run because
request 180 hit a per-minute cap is a bad trade when three other free backends
are idle.

**It switches on exactly one condition, and that restraint is the design.**
Only :class:`~core.llm.errors.LLMRateLimitError` moves to the next backend.
A retired model, a model behind a paid plan, a malformed request, an
authentication failure -- all propagate immediately. Falling through on "this
model is gone" is precisely how a pipeline configured for free models starts
billing someone, which this project forbids outright. The rule is: *cascade when
the request would have worked elsewhere; stop when the configuration is wrong.*

**The chain should end somewhere free and local.** With Ollama last, exhausting
every hosted quota degrades to a slower local answer rather than to no answer.
That is a configuration choice rather than something enforced here -- but it is
the one the composition root makes by default, and the reason this class does
not need a retry timer.

**It is an** :class:`~core.llm.base.LLMProvider` **itself**, so nothing
downstream knows it exists. The pipeline, the agents and the evaluation harness
hold "a provider"; whether that is one backend or four is configuration. That is
ADR-0009's interchangeability claim doing real work rather than being asserted.

**What it does not do.** No timers, no jitter, no circuit breaker, no putting a
spent backend on the naughty step for sixty seconds. A run is bounded by the
orchestrator's budget and the chain is short; the honest version of "wait and
retry the same backend" is a rate limiter on the way in, not a sleep in the way
out.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Sequence
from typing import TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel

from core.llm.base import LLMProvider, LLMUnavailableError
from core.llm.errors import classify_provider_error, is_retryable

__all__ = ["FallbackProvider"]

logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)
ResultT = TypeVar("ResultT")


class FallbackProvider(LLMProvider):
    """Tries each backend in turn, moving on only when rate-limited.

    Args:
        providers: Backends in preference order. The first is used until it
            refuses for quota reasons.

    Raises:
        ValueError: If no providers are given. An empty chain would answer every
            call with the same unhelpful error, and is a configuration mistake
            rather than a degenerate but valid setup.
    """

    def __init__(self, providers: Sequence[LLMProvider]) -> None:
        if not providers:
            raise ValueError("FallbackProvider needs at least one backend to fall back between.")
        self._providers = tuple(providers)

    @property
    def providers(self) -> tuple[LLMProvider, ...]:
        """The chain, in order, so a run can record what it could have used."""
        return self._providers

    @property
    def name(self) -> str:
        """``fallback(groq,openrouter,ollama)`` -- the whole chain, not the head.

        Recorded in :attr:`~core.generation.answer.Answer.metadata` and in the
        evaluation config hash, so a metric is never compared across two runs
        that had different backends available to them.
        """
        return f"fallback({','.join(provider.name for provider in self._providers)})"

    @property
    def model_id(self) -> str:
        """The head of the chain's model -- what a run uses unless it degrades.

        Which backend actually answered is logged per call and is not knowable
        in advance, so this reports intent. :attr:`name` carries the rest.
        """
        return self._providers[0].model_id

    @property
    def supports_tools(self) -> bool:
        """True only if *every* backend supports tools.

        The conservative reading, because the orchestrator branches on this once
        and cannot re-decide after falling back. Claiming tool support that the
        third backend lacks would turn a quota event into a broken run.
        """
        return all(provider.supports_tools for provider in self._providers)

    @property
    def chat_model(self) -> BaseChatModel:
        """The head backend's chat model.

        A genuine limitation, stated rather than hidden: LangGraph's agent
        constructors take a chat model directly, and a raw model handed out here
        cannot fall back -- the chain only protects calls that go through
        :meth:`complete`, :meth:`stream` and :meth:`structured`. Every call in
        this project does; anything reaching for the chat model directly opts
        out of the chain.
        """
        return self._providers[0].chat_model

    def validate(self) -> None:
        """Require that at least one backend can serve.

        Not all of them: a chain whose third link is missing a key is still
        useful, and refusing to start would make adding an optional backend a
        liability.

        Raises:
            LLMUnavailableError: If every backend fails validation, with each
                one's reason, since the fix is usually in one of them.
        """
        reasons: list[str] = []
        for provider in self._providers:
            try:
                provider.validate()
                return
            except LLMUnavailableError as error:
                reasons.append(f"{provider.name}: {error}")
        raise LLMUnavailableError(
            "No configured LLM backend can serve requests. " + " | ".join(reasons)
        )

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        """Generate, falling back on rate limits. See :meth:`LLMProvider.complete`."""
        return self._attempt(lambda provider: provider.complete(prompt, system=system))

    def structured(
        self,
        prompt: str,
        schema: type[SchemaT],
        *,
        system: str | None = None,
    ) -> SchemaT:
        """Generate a validated shape, falling back on rate limits."""
        return self._attempt(lambda provider: provider.structured(prompt, schema, system=system))

    def stream(self, prompt: str, *, system: str | None = None) -> Iterator[str]:
        """Stream, falling back only on a limit hit *before* the first token.

        Once deltas have been yielded the response is partly delivered, and
        switching backends mid-answer would splice two different completions
        into one. So the first chunk is fetched eagerly -- that is where a rate
        limit surfaces -- and a failure after it propagates.
        """
        return self._attempt(lambda provider: _primed(provider.stream(prompt, system=system)))

    def _attempt(self, call: Callable[[LLMProvider], ResultT]) -> ResultT:
        """Run ``call`` against each backend until one answers or one refuses hard."""
        last: Exception | None = None
        for position, provider in enumerate(self._providers):
            try:
                return call(provider)
            except Exception as error:  # noqa: BLE001 - re-raised unless retryable
                classified = classify_provider_error(
                    error, provider=provider.name, model=provider.model_id
                )
                if not is_retryable(classified):
                    raise classified from error
                last = classified
                remaining = len(self._providers) - position - 1
                logger.warning(
                    "%s rate-limited on %s; %d backend(s) left in the chain.",
                    provider.name,
                    provider.model_id,
                    remaining,
                )
        assert last is not None  # noqa: S101 - the loop ran at least once
        raise LLMUnavailableError(
            f"Every backend in the chain was rate-limited or out of quota. Last: {last}"
        ) from last


def _primed(stream: Iterator[str]) -> Iterator[str]:
    """Pull the first delta eagerly, then yield the rest lazily.

    This is what makes a rate limit on a streamed call visible while it is still
    safe to switch backends. Without it the generator would not touch the
    network until the caller iterated, by which point the response has already
    been handed out.
    """
    iterator = iter(stream)
    try:
        first = next(iterator)
    except StopIteration:
        return iter(())

    def chained() -> Iterator[str]:
        yield first
        yield from iterator

    return chained()
