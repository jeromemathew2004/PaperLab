"""The state the research orchestrator holds while a run is in flight.

:class:`ResearchState` is a LangGraph state schema, so it is a ``TypedDict``;
what it carries are the project's frozen dataclasses, keeping ADR-0007's
"dataclasses inside" true where the data actually lives. The specialists do not
read or write it -- they take arguments and return results, which is what keeps
them stateless and independently testable, and the orchestrator is what maps
between the two.

**The reducers are load-bearing.** ``findings`` and ``trace`` are annotated with
``operator.add`` because the orchestrator fans specialist agents out in parallel
(one per sub-task), and concurrent writes to an unannotated LangGraph key raise
``InvalidUpdateError`` rather than merging. Every other key is written by exactly
one node, so it takes the default last-write-wins.

:class:`~core.trace.TraceEvent` is re-exported here because it is what the
agents emit into this state; it is *defined* in :mod:`core.trace` so that
``core/generation/`` can carry one on an answer without importing the agent
package. See that module for why.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Annotated, TypedDict

from core.agents.critique import Critique
from core.generation.answer import Citation
from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = ["Finding", "ResearchState", "TraceEvent"]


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

    error: str | None = None
    """Why this sub-task produced nothing, when it failed. ``None`` on the
    normal path. A finding that failed still *exists* -- that is what makes a
    partial run partial rather than absent, and what lets the answer say which
    part of the question went unresearched."""


class ResearchState(TypedDict):
    """The shared state the research orchestrator holds (ADR-0010)."""

    question: str
    """The user's question, as asked."""

    document_checksums: tuple[str, ...] | None
    """Corpus filter, matching :meth:`~core.retrieval.base.Retriever.retrieve`:
    ``None`` searches every paper."""

    sections: tuple[SectionKind, ...] | None
    """Section filter, same handling."""

    deadline: float
    """``time.monotonic()`` value the run must not outlive. Carried in state
    rather than held on the orchestrator because the orchestrator is shared
    between concurrent runs and a deadline belongs to one of them."""

    tasks: tuple[str, ...]
    """The sub-questions the question was decomposed into. Written once by the
    planning node, then read by the fan-out."""

    findings: Annotated[list[Finding], operator.add]
    """One per sub-task, including the ones that failed. Reducer-annotated:
    written concurrently."""

    passages: tuple[SearchResult, ...]
    """The findings merged into the list that actually went into the answer
    prompt, in prompt order -- so citations resolve against it."""

    text: str
    """The synthesized answer."""

    citations: tuple[Citation, ...]
    """Resolved against :attr:`passages`."""

    prompt: str
    """The exact user-side prompt the answer was generated from."""

    critique: Critique | None
    """The critic's verdict, or ``None`` when no critic is configured or the
    run ran out of time before it."""

    trace: Annotated[list[TraceEvent], operator.add]
    """Every step of the run, aggregated from the agents' own traces and the
    orchestrator's. Reducer-annotated for the same reason as ``findings``."""
