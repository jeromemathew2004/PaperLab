"""The synthesis specialist: graded passages in, cited prose out.

**It answers with ``prompts/qa.yaml`` -- the linear pipeline's own prompt, not a
variant.** That is the point rather than a convenience. ADR-0010 promises the
project can measure whether agents help, and a comparison in which the two
strategies also use different answer prompts measures a confounded pair of
changes: the reader cannot tell an orchestration win from a prompt win. Holding
the prompt fixed makes the difference between ``linear`` and ``agentic`` exactly
what the agent layer does -- how passages are *found*, graded and merged --
which is the claim under test.

So this agent is deliberately thin, and the thinness is the design. What it adds
over calling the provider directly is that citation resolution is bound to the
passage list that was actually rendered: the same sequence goes to
:func:`~core.generation.citations.render_context` and back to
:func:`~core.generation.citations.extract_citations`, so a marker can only
resolve to the passage the model was shown under that number. An orchestrator
merging findings from a fan-out is exactly where those two lists would otherwise
drift apart.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from core.agents.state import TraceEvent
from core.generation.answer import Citation
from core.generation.citations import extract_citations, render_context
from core.generation.linear import NO_CONTEXT_ANSWER, QA_PROMPT_ID
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider
from core.retrieval.vector_store.base import SearchResult

__all__ = ["AGENT_NAME", "Synthesis", "SynthesisAgent"]

AGENT_NAME = "synthesis"
"""What this agent calls itself in a :class:`~core.agents.state.TraceEvent`."""


@dataclass(frozen=True, slots=True)
class Synthesis:
    """A written answer and the evidence trail behind it."""

    text: str
    citations: tuple[Citation, ...]
    """Resolved against the passages this agent was given, in order of first
    appearance. Markers naming a passage that was not supplied are dropped --
    see :mod:`core.generation.citations`."""

    prompt: str
    """The exact user-side prompt sent, passages and all. Empty when no model
    call was made. This is what an agentic run contributes to
    :attr:`~core.generation.answer.Answer.final_prompt`, and the reason a
    Faithfulness judge can score the result at all."""

    trace: tuple[TraceEvent, ...] = ()


class SynthesisAgent:
    """Turns a set of passages into an answer that cites them.

    Args:
        provider: The LLM provider generating the answer.
        prompt: The prompt to answer with. ``None`` loads ``qa.yaml`` -- see the
            module docstring before overriding it, since a per-strategy prompt
            is what stops the linear/agentic comparison from being readable.
    """

    def __init__(self, provider: LLMProvider, *, prompt: Prompt | None = None) -> None:
        self._provider = provider
        self._prompt = prompt if prompt is not None else load_prompt(QA_PROMPT_ID)

    @property
    def prompt(self) -> Prompt:
        """The prompt in use, so a run can record its id and version."""
        return self._prompt

    def run(self, question: str, passages: Sequence[SearchResult]) -> Synthesis:
        """Answer ``question`` from ``passages``.

        Args:
            question: What the answer must address. The user's question for a
                single-task run; for a decomposed one the orchestrator passes
                the original question, not a sub-task, because the reader asked
                that and the merged passages are what answer it.
            passages: The evidence, in the order they should be numbered. This
                exact sequence is what citations resolve against.

        Returns:
            A :class:`Synthesis`. With no passages it carries the same refusal
            sentence the linear pipeline returns
            (:data:`~core.generation.linear.NO_CONTEXT_ANSWER`) and costs no
            model call: the prompt's own rule can only produce a refusal, and
            asking a small model for one risks it answering from prior
            knowledge instead. The constant is shared rather than restated so
            the two strategies decline identically -- two spellings of the same
            refusal would show up in an evaluation as a difference between
            strategies.

        Raises:
            ValueError: If ``question`` is empty or whitespace-only.
            core.llm.base.LLMUnavailableError: If the provider cannot serve.
        """
        if not question.strip():
            raise ValueError("Cannot synthesize an answer to an empty question.")
        if not passages:
            return Synthesis(
                text=NO_CONTEXT_ANSWER,
                citations=(),
                prompt="",
                trace=(
                    TraceEvent(
                        agent=AGENT_NAME,
                        step="synthesize",
                        detail={"passages": "0", "model_call": "false"},
                    ),
                ),
            )

        ordered = tuple(passages)
        final_prompt = self._prompt.render(
            context=render_context(ordered),
            question=question,
        )
        text = self._provider.complete(final_prompt, system=self._prompt.system)
        citations = extract_citations(text, ordered)
        return Synthesis(
            text=text,
            citations=citations,
            prompt=final_prompt,
            trace=(
                TraceEvent(
                    agent=AGENT_NAME,
                    step="synthesize",
                    detail={
                        "passages": str(len(ordered)),
                        "model_call": "true",
                        "prompt": self._prompt.identity,
                        "citations": str(len(citations)),
                    },
                ),
            ),
        )
