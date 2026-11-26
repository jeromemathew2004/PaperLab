"""One step of a run, recorded so the run can be explained afterwards.

Lives at the top of ``core/`` rather than inside ``core/agents/`` because three
unrelated layers consume it: the agents emit trace events, an
:class:`~core.generation.answer.Answer` carries them, and the API and evaluation
harness read them. Putting the type under ``core/agents/`` would make
``core/generation/`` import the agent package to describe its own audit record --
the wrong direction, and one that would break the property the triage order in
``docs/build-plan.md`` depends on: that the ``linear`` strategy survives the
agent layer being cut.

**Why the trace is a requirement rather than logging.** The linear pipeline can
put ``final_prompt`` on its answer and be done: one model call, one prompt. A
multi-turn agentic run has no single prompt, so the equivalent evidence is the
sequence of steps -- every node entered, every query tried, every verdict.
Without it, Faithfulness over an agentic run is not computable at all
(``docs/adr/0010-multi-agent-architecture.md``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["TraceEvent"]


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One step an agent or pipeline took, as it will be persisted and replayed.

    ``detail`` is a flat string-to-string mapping for the same reason
    :attr:`~core.generation.answer.Answer.metadata` is: it is destined for a
    JSONB column and a trace viewer, and both want a shape that is stable to
    compare and cheap to render. Numbers are stringified rather than typed,
    which costs nothing at this size and keeps a heterogeneous ``dict[str,
    Any]`` -- and the ``isinstance`` checks that follow one -- out of the
    persistence path.
    """

    agent: str
    """Which agent emitted this (``supervisor``, ``orchestrator``,
    ``retrieval``, ``synthesis``, ``critique``)."""

    step: str
    """The node or tool, e.g. ``retrieve``, ``grade``, ``rewrite``."""

    detail: dict[str, str] = field(default_factory=dict)
    """What that step did: the query issued, the verdict, how many hits."""
