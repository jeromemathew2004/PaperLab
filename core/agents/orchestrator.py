"""The research orchestrator: *how* a request executes.

The layer that makes this more than a router (ADR-0010). It decomposes a
question into sub-questions, fans a stateless
:class:`~core.agents.retrieval.RetrievalAgent` out across them in parallel,
merges what they found, synthesizes one answer, and has it critiqued -- holding
the shared :class:`~core.agents.state.ResearchState` throughout so the
specialists never have to.

Four decisions are load-bearing.

**Merging is round-robin across findings, not concatenation.** Taking each
sub-task's best passage, then each one's second, and so on, means every
sub-question is represented in the prompt. Concatenating in task order lets the
first sub-task fill the budget and the last contribute nothing -- which would
make decomposition actively harmful, since the question would be answered from a
*subset* of one part of itself.

**The merged list is capped at the same width the linear pipeline uses**
(:data:`~core.reranking.base.DEFAULT_TOP_N`). A single-task agentic run
therefore puts exactly as many passages in the prompt as a linear run does, so
"does the agent layer help?" is a question about which passages were found
rather than how many were shown -- the same reasoning that ties retrieval depth
to the reranker in :mod:`core.generation.linear`.

**A failed sub-task is a finding, not an exception.** One specialist raising
must not lose the work of the others, so the fan-out node catches, records the
error on an empty :class:`~core.agents.state.Finding`, and lets the run
continue. The answer is then built from what did succeed, and the trace says
what did not. The single exception is the provider being unreachable: synthesis
needs it too, so that failure surfaces rather than producing a confident answer
about nothing.

**The budget bounds the run, not the agents.** ``max_tasks`` is the fan-out
width and ``max_wall_seconds`` a deadline carried in state. The deadline can skip
*remaining retrieval* and the *critique*, never the synthesis: an answer produced
late is a result, and a run that times out into silence is not. Each agent's own
attempt cap still applies underneath.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypedDict, cast

from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field

from core.agents.critique import Critique, CritiqueAgent
from core.agents.retrieval import RetrievalAgent
from core.agents.state import Finding, ResearchState
from core.agents.synthesis import SynthesisAgent
from core.generation.answer import Citation
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider, LLMUnavailableError
from core.parser.document import SectionKind
from core.reranking.base import DEFAULT_TOP_N
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = [
    "AGENT_NAME",
    "PLAN_PROMPT_ID",
    "Budget",
    "ResearchOrchestrator",
    "ResearchPlan",
    "ResearchResult",
]

AGENT_NAME = "orchestrator"
"""What this layer calls itself in a :class:`~core.trace.TraceEvent`."""

PLAN_PROMPT_ID = "research_plan"

DEFAULT_MAX_TASKS = 3
"""Sub-questions a run may fan out to.

Three, because each one costs a full retrieval agent -- up to two searches, a
grade and a rewrite -- and the marginal sub-question is usually a rephrasing of
one already planned. Set to 1 to skip planning entirely, which is both the
cheapest configuration and the cleanest ablation: it isolates the self-correction
loop from decomposition.
"""

DEFAULT_MAX_WALL_SECONDS = 180.0
"""How long a run may take before it stops starting new work.

Generous, because the default backend is a local model on whatever hardware the
checkout is on, and a budget that fires during normal operation is a bug
generator rather than a safeguard. It exists to bound a runaway loop, not to
enforce latency.
"""


@dataclass(frozen=True, slots=True)
class Budget:
    """Hard per-run limits (ADR-0010).

    Raises:
        ValueError: If either limit is not positive. A zero-task budget cannot
            produce an answer and a zero-second one is already expired, so both
            are configuration mistakes rather than degenerate runs.
    """

    max_tasks: int = DEFAULT_MAX_TASKS
    max_wall_seconds: float = DEFAULT_MAX_WALL_SECONDS

    def __post_init__(self) -> None:
        if self.max_tasks < 1:
            raise ValueError(f"max_tasks must be at least 1; got {self.max_tasks}.")
        if self.max_wall_seconds <= 0:
            raise ValueError(f"max_wall_seconds must be positive; got {self.max_wall_seconds}.")


class ResearchPlan(BaseModel):
    """The planner's decomposition of a question.

    Field descriptions reach the model as the schema (see
    :meth:`~core.llm.base.LLMProvider.structured`), so they are prompt text.
    """

    tasks: list[str] = Field(
        default_factory=list,
        description=(
            "The sub-questions to search for separately, each answerable on its own "
            "and none depending on another's answer. Most questions need exactly one: "
            "the question itself, unchanged."
        ),
    )


@dataclass(frozen=True, slots=True)
class ResearchResult:
    """Everything one orchestrated run produced."""

    question: str
    text: str
    citations: tuple[Citation, ...]
    """Resolved against :attr:`passages`, in order of first appearance."""

    tasks: tuple[str, ...]
    findings: tuple[Finding, ...]
    passages: tuple[SearchResult, ...]
    """The merged list that went into the prompt, in prompt order."""

    prompt: str
    critique: Critique | None
    trace: tuple[TraceEvent, ...]

    @property
    def partial(self) -> bool:
        """Whether any sub-task failed outright.

        Distinct from a *weak* finding: a sub-task that searched and found
        little still contributes what it found, while a failed one contributes
        nothing and its part of the question went unresearched. The API surfaces
        this so an answer built on half a plan is not read as a whole one.
        """
        return any(finding.error is not None for finding in self.findings)


class _TaskPayload(TypedDict):
    """What one fanned-out retrieval agent is given.

    A ``Send`` payload rather than the shared state: the specialist gets exactly
    its own sub-task, which is what keeps it stateless and what stops two
    parallel branches reading each other's half-written work.
    """

    task: str
    document_checksums: tuple[str, ...] | None
    sections: tuple[SectionKind, ...] | None
    deadline: float


class ResearchOrchestrator:
    """Plans, fans out, merges, synthesizes and critiques one research run.

    Args:
        retrieval: The specialist fanned out across sub-tasks. One instance is
            reused for every branch -- it holds no per-run state, which is the
            property that makes the fan-out safe.
        synthesis: Writes the answer from the merged passages.
        provider: The LLM provider used for planning. The specialists hold their
            own; this one is only for decomposition, so a deployment can point
            planning at a larger model without touching the rest.
        critique: Optional. ``None`` skips the review entirely, which is the
            first cut in the triage order in ``docs/build-plan.md`` -- so
            dropping the critic is a configuration change, not a code change.
        plan_prompt: ``None`` loads ``prompts/research_plan.yaml``.
        budget: Per-run limits.
        max_passages: Passages the merged list is capped at. Defaults to the
            linear pipeline's width; see the module docstring.

    Raises:
        ValueError: If ``max_passages`` is less than 1.
        core.generation.prompts.PromptError: If the prompt file is missing or
            malformed.
    """

    def __init__(
        self,
        retrieval: RetrievalAgent,
        synthesis: SynthesisAgent,
        provider: LLMProvider,
        *,
        critique: CritiqueAgent | None = None,
        plan_prompt: Prompt | None = None,
        budget: Budget | None = None,
        max_passages: int = DEFAULT_TOP_N,
    ) -> None:
        if max_passages < 1:
            raise ValueError(f"max_passages must be at least 1; got {max_passages}.")
        self._retrieval = retrieval
        self._synthesis = synthesis
        self._provider = provider
        self._critique = critique
        self._plan_prompt = plan_prompt if plan_prompt is not None else load_prompt(PLAN_PROMPT_ID)
        self._budget = budget if budget is not None else Budget()
        self._max_passages = max_passages
        self._graph = self._build_graph()

    @property
    def budget(self) -> Budget:
        """The limits this orchestrator runs under, so a run can record them."""
        return self._budget

    def run(
        self,
        question: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> ResearchResult:
        """Research and answer ``question``.

        Args:
            question: The user's question, as asked.
            document_checksums: Restrict retrieval to these papers. ``None`` or
                empty searches all of them.
            sections: Restrict to these section kinds, same handling.

        Returns:
            A :class:`ResearchResult`. Finding nothing is a normal outcome that
            returns the same refusal the linear pipeline gives; a sub-task
            failing is reported through :attr:`ResearchResult.partial` and the
            trace rather than raised.

        Raises:
            ValueError: If ``question`` is empty or whitespace-only.
            core.llm.base.LLMUnavailableError: If the provider cannot serve.
                Not caught: every stage needs it, so an unreachable backend is a
                failed run rather than a partial one.
        """
        if not question.strip():
            raise ValueError("Cannot research an empty question.")
        initial: ResearchState = {
            "question": question,
            "document_checksums": tuple(document_checksums) if document_checksums else None,
            "sections": tuple(sections) if sections else None,
            "deadline": time.monotonic() + self._budget.max_wall_seconds,
            "tasks": (),
            "findings": [],
            "passages": (),
            "text": "",
            "citations": (),
            "prompt": "",
            "critique": None,
            "trace": [],
        }
        final = cast("ResearchState", self._graph.invoke(initial))
        return ResearchResult(
            question=question,
            text=final["text"],
            citations=final["citations"],
            tasks=final["tasks"],
            findings=tuple(final["findings"]),
            passages=final["passages"],
            prompt=final["prompt"],
            critique=final["critique"],
            trace=tuple(final["trace"]),
        )

    def _build_graph(self) -> CompiledStateGraph[ResearchState, None, ResearchState, ResearchState]:
        """Compile plan → fan-out → synthesize → critique once, at construction."""
        builder: StateGraph[ResearchState, None, ResearchState, ResearchState] = StateGraph(
            ResearchState
        )
        builder.add_node("plan", self._plan)
        # The fan-out node is the one node that does not read the shared state:
        # each branch is handed its own `Send` payload, which is what keeps two
        # parallel branches from reading each other's half-written work.
        builder.add_node("research", self._research, input_schema=_TaskPayload)
        builder.add_node("synthesize", self._synthesize)
        builder.add_node("critique", self._review)
        builder.set_entry_point("plan")
        builder.add_conditional_edges("plan", self._fan_out, ["research"])
        builder.add_edge("research", "synthesize")
        builder.add_edge("synthesize", "critique")
        builder.add_edge("critique", END)
        return builder.compile()

    def _plan(self, state: ResearchState) -> dict[str, object]:
        """Decompose the question, or decline to and use it as it stands."""
        question = state["question"]
        if self._budget.max_tasks == 1:
            return {
                "tasks": (question,),
                "trace": [
                    TraceEvent(
                        agent=AGENT_NAME,
                        step="plan",
                        detail={"tasks": "1", "model_call": "false"},
                    )
                ],
            }
        plan = self._provider.structured(
            self._plan_prompt.render(question=question),
            ResearchPlan,
            system=self._plan_prompt.system,
        )
        tasks = _clean_tasks(plan.tasks, question, self._budget.max_tasks)
        return {
            "tasks": tasks,
            "trace": [
                TraceEvent(
                    agent=AGENT_NAME,
                    step="plan",
                    detail={
                        "tasks": str(len(tasks)),
                        "model_call": "true",
                        "prompt": self._plan_prompt.identity,
                        "plan": " | ".join(tasks),
                    },
                )
            ],
        }

    def _fan_out(self, state: ResearchState) -> list[Send]:
        """Start one retrieval agent per sub-task, in parallel."""
        return [
            Send(
                "research",
                _TaskPayload(
                    task=task,
                    document_checksums=state["document_checksums"],
                    sections=state["sections"],
                    deadline=state["deadline"],
                ),
            )
            for task in state["tasks"]
        ]

    def _research(self, state: _TaskPayload) -> dict[str, object]:
        """Run one sub-task, turning any failure into a reported finding.

        ``state`` here is the branch's own :class:`_TaskPayload`, not the shared
        :class:`~core.agents.state.ResearchState`. The parameter is named
        ``state`` because LangGraph's node protocol matches on that name.
        """
        task = state["task"]
        if time.monotonic() > state["deadline"]:
            return _failed(task, "The run's time budget was spent before this sub-task started.")
        try:
            finding = self._retrieval.run(
                task,
                document_checksums=state["document_checksums"],
                sections=state["sections"],
            )
        except LLMUnavailableError:
            # Synthesis needs the same provider, so a run that swallowed this
            # would answer from nothing and look confident doing it.
            raise
        except Exception as error:  # noqa: BLE001 - see the module docstring
            return _failed(task, f"{type(error).__name__}: {error}")
        return {"findings": [finding], "trace": list(finding.trace)}

    def _synthesize(self, state: ResearchState) -> dict[str, object]:
        """Merge what the branches found and write one answer from it."""
        merged = merge_passages(state["findings"], self._max_passages)
        result = self._synthesis.run(state["question"], merged)
        return {
            "passages": merged,
            "text": result.text,
            "citations": result.citations,
            "prompt": result.prompt,
            "trace": [
                TraceEvent(
                    agent=AGENT_NAME,
                    step="merge",
                    detail={
                        "findings": str(len(state["findings"])),
                        "passages": str(len(merged)),
                        "cap": str(self._max_passages),
                    },
                ),
                *result.trace,
            ],
        }

    def _review(self, state: ResearchState) -> dict[str, object]:
        """Check the answer, unless there is no critic or no time left."""
        if self._critique is None:
            return {}
        if time.monotonic() > state["deadline"]:
            return {
                "trace": [
                    TraceEvent(
                        agent=AGENT_NAME,
                        step="critique_skipped",
                        detail={"reason": "The run's time budget was spent."},
                    )
                ]
            }
        critique = self._critique.run(state["question"], state["text"], state["passages"])
        return {"critique": critique, "trace": list(critique.trace)}


def merge_passages(findings: Sequence[Finding], limit: int) -> tuple[SearchResult, ...]:
    """Interleave the findings' passages by rank, deduplicated, up to ``limit``.

    Args:
        findings: What each sub-task found, in plan order.
        limit: Maximum passages to keep.

    Returns:
        Each finding's best passage first, then each finding's second, and so
        on, stopping at ``limit``. A chunk found by two sub-tasks appears once,
        at its earliest position -- duplicates in a prompt spend context on
        text the model has already read and would let one passage be cited
        under two numbers.
    """
    merged: list[SearchResult] = []
    seen: set[str] = set()
    depth = max((len(finding.passages) for finding in findings), default=0)
    for rank in range(depth):
        for finding in findings:
            if rank >= len(finding.passages):
                continue
            result = finding.passages[rank]
            if result.chunk.id in seen:
                continue
            seen.add(result.chunk.id)
            merged.append(result)
            if len(merged) == limit:
                return tuple(merged)
    return tuple(merged)


def _clean_tasks(tasks: Sequence[str], question: str, limit: int) -> tuple[str, ...]:
    """Normalize a plan into sub-questions worth spending an agent on.

    Blank entries are dropped and repeats collapsed -- both are common in small
    models' list output, and each one would otherwise cost a full retrieval
    agent. An empty plan falls back to the question itself rather than
    researching nothing.
    """
    cleaned = tuple(dict.fromkeys(task.strip() for task in tasks if task.strip()))[:limit]
    return cleaned or (question,)


def _failed(task: str, reason: str) -> dict[str, object]:
    """The state update for a sub-task that produced nothing."""
    event = TraceEvent(
        agent=AGENT_NAME,
        step="task_failed",
        detail={"task": task, "error": reason},
    )
    return {
        "findings": [
            Finding(
                task=task,
                queries=(),
                passages=(),
                sufficient=False,
                trace=(event,),
                error=reason,
            )
        ],
        "trace": [event],
    }
