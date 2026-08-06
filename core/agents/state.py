"""What the agent layer carries between its nodes, and what it records doing.

Two things live here, and both exist because an agentic run has to be *auditable
afterwards* to the same standard a linear one is. The linear pipeline can put
``final_prompt`` on its :class:`~core.generation.answer.Answer` and be done: one
model call, one prompt. A multi-turn run has no single prompt, so the equivalent
evidence is the trace -- every node entered, every query tried, every verdict --
without which Faithfulness over an agentic run is not computable at all
(``docs/adr/0010-multi-agent-architecture.md``).

:class:`ResearchState` is the orchestrator's LangGraph state, defined here rather
than beside the orchestrator so the specialists can be written and tested against
the shape they feed. It is deliberately small: it carries what the Day-13
specialists produce, and Day 14 adds the fields its own graph produces. A key
added to a ``TypedDict`` is a one-line change; a key guessed at now and wired
wrongly is not.

**The reducers are load-bearing.** ``findings`` and ``trace`` are annotated with
``operator.add`` because the orchestrator fans specialist agents out in parallel
(one per paper, or per theme), and concurrent writes to an unannotated LangGraph
key raise ``InvalidUpdateError`` rather than merging. Every other key is written
by exactly one node, so it takes the default last-write-wins.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from typing import Annotated, TypedDict

from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult

__all__ = ["Finding", "ResearchState", "TraceEvent"]


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One step an agent took, as it will be persisted and replayed.

    ``detail`` is a flat string-to-string mapping for the same reason
    :attr:`~core.generation.answer.Answer.metadata` is: it is destined for a
    JSONB column and a trace viewer, and both want a shape that is stable to
    compare and cheap to render. Numbers are stringified rather than typed,
    which costs nothing at this size and keeps a heterogeneous ``dict[str,
    Any]`` -- and the ``isinstance`` checks that follow one -- out of the
    persistence path.
    """

    agent: str
    """Which agent emitted this (``retrieval``, ``synthesis``, ``critique``)."""

    step: str
    """The node or tool, e.g. ``retrieve``, ``grade``, ``rewrite``."""

    detail: dict[str, str] = field(default_factory=dict)
    """What that step did: the query issued, the verdict, how many hits."""


@dataclass(frozen=True, slots=True)
class Finding:
    """What one :class:`~core.agents.retrieval.RetrievalAgent` run produced.

    The unit the orchestrator fans out and collects: one sub-task in, one
    finding out. Keeping the *queries* alongside the passages is what makes the
    self-correction loop measurable -- a finding reached on the third rewrite
    and one reached immediately are different results, and only the query
    history distinguishes them after the fact.
    """

    task: str
    """The sub-question this answers, as the orchestrator posed it."""

    queries: tuple[str, ...]
    """Every search query actually issued, in order. The first is ``task``
    itself; later entries are rewrites."""

    passages: tuple[SearchResult, ...]
    """The best passages found, in prompt order."""

    sufficient: bool
    """The grader's last verdict. ``False`` here is a *reported* outcome, not an
    error: the orchestrator decides whether a weak finding is worth synthesizing
    from, and an answer built on one should be scored as such rather than
    silently presented as if retrieval had succeeded."""

    trace: tuple[TraceEvent, ...] = ()


class ResearchState(TypedDict):
    """The shared state the research orchestrator holds (ADR-0010).

    Specialist agents do not read or write this -- they take arguments and
    return results, which is what keeps them stateless and independently
    testable. The orchestrator is what maps between the two.
    """

    question: str
    """The user's question, as asked."""

    document_checksums: tuple[str, ...] | None
    """Corpus filter, matching :meth:`~core.retrieval.base.Retriever.retrieve`:
    ``None`` searches every paper."""

    sections: tuple[SectionKind, ...] | None
    """Section filter, same handling."""

    tasks: tuple[str, ...]
    """The sub-questions the orchestrator decomposed the question into. Written
    once by the planning node, then read by the fan-out."""

    findings: Annotated[list[Finding], operator.add]
    """One per completed sub-task. Reducer-annotated: written concurrently."""

    trace: Annotated[list[TraceEvent], operator.add]
    """Every step of the run, aggregated from the agents' own traces and the
    orchestrator's. Reducer-annotated for the same reason."""
