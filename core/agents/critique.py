"""The critique specialist: does the answer actually say what the passages say?

Two checks, in that order, and the split is the whole design.

**The deterministic one runs first and needs no model.** A marker naming a
passage that was never supplied is an invented reference, and that is decidable
by counting: :func:`~core.generation.citations.extract_citations` resolves the
markers it can, so any marker in the text without a resolved citation is one the
model made up. This is the check ADR-0010 describes as "verifies every claim maps
to a real retrieved chunk", and doing it in Python rather than asking a model
means it cannot itself hallucinate -- a critic that misses invented citations is
worse than no critic, because it launders them.

**The model check is for what arithmetic cannot see**: a claim that cites a real
passage which does not support it. That needs reading, so it costs one call.

The agent reports; it does not repair. A critic that rewrites answers is a second
generator whose output nothing checks, and the useful product here is the
*finding* -- surfaced in the trace, stored with the answer, and available to the
orchestrator as grounds for one more synthesis attempt (Day 14) or to the
evaluation harness as a cheap proxy for Citation Faithfulness.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field

from core.agents.state import TraceEvent
from core.generation.citations import CITATION_PATTERN, render_context
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider
from core.retrieval.vector_store.base import SearchResult

__all__ = ["AGENT_NAME", "CRITIQUE_PROMPT_ID", "ClaimReview", "Critique", "CritiqueAgent"]

AGENT_NAME = "critique"
"""What this agent calls itself in a :class:`~core.agents.state.TraceEvent`."""

CRITIQUE_PROMPT_ID = "critique"

NO_PASSAGES_ISSUE = "The answer was written without any passages to draw on."
UNCITED_ISSUE = "The answer cites no passages."


class ClaimReview(BaseModel):
    """The reviewer's verdict on one answer.

    Field descriptions reach the model as the schema (see
    :meth:`~core.llm.base.LLMProvider.structured`), so they are prompt text.
    """

    supported: bool = Field(
        description=(
            "True if every factual claim in the answer is stated or directly entailed by "
            "the passages, false if any claim goes beyond them."
        )
    )
    unsupported_claims: list[str] = Field(
        default_factory=list,
        description=(
            "Each unsupported claim, quoted from the answer verbatim so a reader can find "
            "it. Empty when supported is true."
        ),
    )


@dataclass(frozen=True, slots=True)
class Critique:
    """What the critic found."""

    supported: bool
    """``True`` only if both checks passed. An answer with an invented citation
    is unsupported however well the model reviewed its prose -- the two checks
    are conjunctive because they catch different failures."""

    unsupported_claims: tuple[str, ...] = ()
    """Claims the reviewer could not tie to a passage, quoted from the answer."""

    invented_markers: tuple[int, ...] = ()
    """Citation numbers in the text naming a passage that was never supplied.
    Kept separate from :attr:`unsupported_claims` because this one is decided
    arithmetically: it is a fact about the text, not a judgement about it."""

    trace: tuple[TraceEvent, ...] = ()


class CritiqueAgent:
    """Checks a generated answer against the passages it was written from.

    Args:
        provider: The LLM provider performing the reading half of the check.
        prompt: ``None`` loads ``prompts/critique.yaml``.
    """

    def __init__(self, provider: LLMProvider, *, prompt: Prompt | None = None) -> None:
        self._provider = provider
        self._prompt = prompt if prompt is not None else load_prompt(CRITIQUE_PROMPT_ID)

    @property
    def prompt(self) -> Prompt:
        """The prompt in use, so a run can record its id and version."""
        return self._prompt

    def run(self, question: str, text: str, passages: Sequence[SearchResult]) -> Critique:
        """Review ``text`` as an answer to ``question`` drawn from ``passages``.

        Args:
            question: The question the answer was written for.
            text: The generated answer, exactly as produced.
            passages: The passages it was written from, in the order they were
                numbered in its prompt. Numbering must match, or the invented-
                marker check judges against the wrong list.

        Returns:
            A :class:`Critique`. Two cases short-circuit before the model call
            because their verdict cannot depend on reading: an answer written
            from no passages, and an answer that cites nothing at all. The
            second mirrors :attr:`~core.generation.answer.Answer.is_grounded` --
            an uncited answer cannot be grounded whatever a judge would say --
            and spending a call to confirm it would be paying to be told what is
            already known.

        Raises:
            ValueError: If ``question`` or ``text`` is empty or whitespace-only.
            core.llm.base.LLMUnavailableError: If the provider cannot serve.
        """
        if not question.strip():
            raise ValueError("Cannot critique an answer to an empty question.")
        if not text.strip():
            raise ValueError("Cannot critique an empty answer.")

        ordered = tuple(passages)
        if not ordered:
            return _short_circuit(NO_PASSAGES_ISSUE, "no_passages")

        invented = _invented_markers(text, len(ordered))
        if not _cites_anything(text, len(ordered)):
            return _short_circuit(UNCITED_ISSUE, "uncited", invented=invented)

        review = self._provider.structured(
            self._prompt.render(
                context=render_context(ordered),
                question=question,
                answer=text,
            ),
            ClaimReview,
            system=self._prompt.system,
        )
        unsupported = tuple(claim for claim in review.unsupported_claims if claim.strip())
        supported = review.supported and not unsupported and not invented
        return Critique(
            supported=supported,
            unsupported_claims=unsupported,
            invented_markers=invented,
            trace=(
                TraceEvent(
                    agent=AGENT_NAME,
                    step="review",
                    detail={
                        "supported": str(supported).lower(),
                        "unsupported_claims": str(len(unsupported)),
                        "invented_markers": ",".join(str(m) for m in invented),
                        "prompt": self._prompt.identity,
                    },
                ),
            ),
        )


def _markers(text: str) -> tuple[int, ...]:
    """Every citation number appearing in ``text``, in order, deduplicated."""
    seen: list[int] = []
    for match in CITATION_PATTERN.finditer(text):
        marker = int(match.group(1))
        if marker not in seen:
            seen.append(marker)
    return tuple(seen)


def _invented_markers(text: str, passage_count: int) -> tuple[int, ...]:
    """Markers naming a passage outside the range the model was given."""
    return tuple(m for m in _markers(text) if not 1 <= m <= passage_count)


def _cites_anything(text: str, passage_count: int) -> bool:
    """Whether any marker in ``text`` resolves to a real passage."""
    return any(1 <= m <= passage_count for m in _markers(text))


def _short_circuit(issue: str, step: str, *, invented: tuple[int, ...] = ()) -> Critique:
    """Build the verdict for a case decided without a model call."""
    return Critique(
        supported=False,
        unsupported_claims=(issue,),
        invented_markers=invented,
        trace=(
            TraceEvent(
                agent=AGENT_NAME,
                step=step,
                detail={"supported": "false", "model_call": "false", "issue": issue},
            ),
        ),
    )
