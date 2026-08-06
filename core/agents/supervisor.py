"""The supervisor: which capability does this request want? Nothing else.

The top layer of ADR-0010, and deliberately the smallest. It holds no tools,
touches no corpus, and never answers -- it maps a free-form request onto one of
three capabilities so something else can serve it. Keeping it decision-only is
what stops it becoming a second orchestrator: a router that starts retrieving is
a router whose failures are indistinguishable from retrieval's.

**The output is enum-constrained, not parsed.** :class:`Intent` is a
``StrEnum`` on a Pydantic field, so the model's answer is validated against the
three legal values before this module sees it (ADR-0007). A classifier whose
output has to be matched against prose is a classifier with a fourth, silent
outcome.

**Ambiguity resolves to QA, by rule rather than by chance.** The prompt says so
and :data:`DEFAULT_INTENT` is the fallback when routing is skipped. QA is the
capability that can answer the widest range of requests, so a misroute *into* it
costs the user a less specialised answer, while a misroute *out of* it can cost
them an answer entirely.

**When to skip it.** A route that already declares its intent --
``POST /v1/literature-review`` knows what it is -- must not pay a model call to
be told. Only free-form ``POST /v1/query`` needs classification. Today the
capabilities it routes *to* do not all exist: literature review lands on Day 17
and comparison on Day 18. Until then the API records the classification on the
answer and serves every request through the QA path, which is honest -- the user
gets a cited answer to what they asked -- rather than refusing a request the
platform could partly serve.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, Field

from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider
from core.trace import TraceEvent

__all__ = [
    "AGENT_NAME",
    "SUPERVISOR_PROMPT_ID",
    "DEFAULT_INTENT",
    "Intent",
    "IntentDecision",
    "Routing",
    "Supervisor",
]

AGENT_NAME = "supervisor"
"""What this agent calls itself in a :class:`~core.agents.state.TraceEvent`."""

SUPERVISOR_PROMPT_ID = "supervisor"


class Intent(StrEnum):
    """The capabilities a request can be routed to (``PRD.md`` §5a).

    A ``StrEnum`` so the values are what appear in JSON, an API response and a
    stored trace without a conversion step -- the same reason the database
    enums are spelled in lowercase.
    """

    QA = "qa"
    LITERATURE_REVIEW = "literature_review"
    COMPARISON = "comparison"


DEFAULT_INTENT = Intent.QA
"""What an unrouted request is served as. See the module docstring."""


class IntentDecision(BaseModel):
    """The supervisor's structured answer.

    Field descriptions reach the model as the schema (see
    :meth:`~core.llm.base.LLMProvider.structured`), so they are prompt text.
    """

    intent: Intent = Field(
        description=(
            "The single capability this request wants: qa to answer a question from the "
            "papers, literature_review to survey what a body of work says, comparison to "
            "set specific papers or approaches side by side."
        )
    )
    reason: str = Field(
        default="",
        description="One short sentence saying what in the request decided it.",
    )


@dataclass(frozen=True, slots=True)
class Routing:
    """Where a request was sent, and why."""

    intent: Intent
    reason: str = ""
    trace: tuple[TraceEvent, ...] = ()


class Supervisor:
    """Classifies a free-form request into exactly one capability.

    Args:
        provider: The LLM provider doing the classification. No tools are
            given to it -- see the module docstring.
        prompt: ``None`` loads ``prompts/supervisor.yaml``.
    """

    def __init__(self, provider: LLMProvider, *, prompt: Prompt | None = None) -> None:
        self._provider = provider
        self._prompt = prompt if prompt is not None else load_prompt(SUPERVISOR_PROMPT_ID)

    @property
    def prompt(self) -> Prompt:
        """The prompt in use, so a run can record its id and version."""
        return self._prompt

    def route(self, question: str) -> Routing:
        """Decide which capability should serve ``question``.

        Args:
            question: The request, in the user's own words.

        Returns:
            A :class:`Routing`. The intent is one of the three legal values by
            construction -- an out-of-range answer fails validation inside
            :meth:`~core.llm.base.LLMProvider.structured` rather than reaching
            a caller as a fourth outcome.

        Raises:
            ValueError: If ``question`` is empty or whitespace-only.
            core.llm.base.LLMUnavailableError: If the provider cannot serve.
        """
        if not question.strip():
            raise ValueError("Cannot route an empty request.")
        decision = self._provider.structured(
            self._prompt.render(question=question),
            IntentDecision,
            system=self._prompt.system,
        )
        return Routing(
            intent=decision.intent,
            reason=decision.reason,
            trace=(
                TraceEvent(
                    agent=AGENT_NAME,
                    step="route",
                    detail={
                        "intent": decision.intent.value,
                        "reason": decision.reason,
                        "prompt": self._prompt.identity,
                    },
                ),
            ),
        )
