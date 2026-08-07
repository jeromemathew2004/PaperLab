"""Researching a set of papers one branch each, shared by review and comparison.

Both cross-paper features fan a :class:`~core.agents.retrieval.RetrievalAgent`
out **per paper** rather than per sub-question, for the same reason: a branch per
sub-question returns the best passages *overall*, which is systematically the
strongest one or two papers, and neither "what does this literature say" nor "how
do these papers differ" can be answered from a corpus that quietly dropped three
of five documents.

What differs between the two is what they *select* (a search for a topic, or an
explicit list of papers) and what they *write* (sections of a review, or axes of
a comparison). The fan-out in between is identical -- same budget check, same
partial-failure rule, same trace shape -- so it lives here and is called twice,
rather than existing twice and drifting.

**Partial failure is a result, not an exception.** One paper's branch failing
must not lose the other four, so a failed branch becomes a
:class:`PaperContribution` carrying its reason. The one exception is
:class:`~core.llm.base.LLMUnavailableError`: synthesis needs the same provider,
so a run that swallowed it would write about a body of work it never read.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

from core.agents.retrieval import RetrievalAgent
from core.agents.state import Finding
from core.agents.tools import PaperSummary
from core.llm.base import LLMUnavailableError
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = [
    "PaperContribution",
    "as_finding",
    "failed_contribution",
    "render_papers",
    "research_papers",
]


@dataclass(frozen=True, slots=True)
class PaperContribution:
    """What one paper contributed to a cross-paper synthesis."""

    paper: PaperSummary
    passages: tuple[SearchResult, ...]
    sufficient: bool
    """Whether the retrieval agent judged this paper's passages adequate.
    ``False`` is informative rather than fatal: a paper that turned out to have
    little to say still belongs in the record of what was searched."""

    error: str | None = None
    """Why this paper contributed nothing, when its branch failed."""


def research_papers(
    retrieval: RetrievalAgent,
    topic: str,
    papers: Sequence[PaperSummary],
    *,
    deadline: float,
    passages_per_paper: int,
    agent_name: str,
    trace: list[TraceEvent],
) -> tuple[PaperContribution, ...]:
    """Run one retrieval agent per paper, each restricted to that paper.

    Args:
        retrieval: The specialist, reused across branches -- it holds no per-run
            state.
        topic: What each branch searches its paper for.
        papers: The papers to research, in the order they will be presented.
        deadline: Monotonic time after which remaining papers are abandoned
            rather than started, so a slow branch cannot spend the whole budget
            and leave the synthesis with nothing.
        passages_per_paper: Passages kept from each paper's finding.
        agent_name: What the caller calls itself in a trace event.
        trace: Appended to in place, so a partial run still explains itself.

    Returns:
        One contribution per paper, in input order, including failed ones.

    Raises:
        core.llm.base.LLMUnavailableError: If the backend cannot serve. See the
            module docstring.
    """
    contributions: list[PaperContribution] = []
    for paper in papers:
        if time.monotonic() > deadline:
            contributions.append(
                failed_contribution(paper, "The run's time budget was spent before this paper.")
            )
            trace.append(_failure_event(agent_name, paper, "budget"))
            continue
        try:
            finding = retrieval.run(topic, document_checksums=[paper.checksum])
        except LLMUnavailableError:
            raise
        except Exception as error:  # noqa: BLE001 - one paper must not lose the rest
            contributions.append(failed_contribution(paper, f"{type(error).__name__}: {error}"))
            trace.append(_failure_event(agent_name, paper, type(error).__name__))
            continue
        contributions.append(
            PaperContribution(
                paper=paper,
                passages=finding.passages[:passages_per_paper],
                sufficient=finding.sufficient,
            )
        )
        trace.extend(finding.trace)
    return tuple(contributions)


def render_papers(contributions: Sequence[PaperContribution]) -> str:
    """Label the papers so the model can attribute a claim to the right one.

    Numbered from 1 and in prompt order, which is what lets a synthesis say
    "paper 2 reports" and mean something checkable.
    """
    lines = []
    for position, contribution in enumerate(contributions, start=1):
        paper = contribution.paper
        authors = ", ".join(paper.authors[:3]) or "unknown authors"
        year = paper.year or "n.d."
        lines.append(f"{position}. {paper.title or '(untitled)'} — {authors}, {year}")
    return "\n".join(lines)


def as_finding(contribution: PaperContribution) -> Finding:
    """Adapt a contribution for :func:`~core.agents.orchestrator.merge_passages`.

    Reusing that function keeps one definition of "interleave several sources
    fairly" in the codebase -- here it means every *paper* is represented in the
    prompt rather than every sub-question, the same fairness property applied to
    a different axis.
    """
    return Finding(
        task=contribution.paper.checksum,
        queries=(),
        passages=contribution.passages,
        sufficient=contribution.sufficient,
        error=contribution.error,
    )


def failed_contribution(paper: PaperSummary, reason: str) -> PaperContribution:
    """The contribution of a paper whose branch produced nothing."""
    return PaperContribution(paper=paper, passages=(), sufficient=False, error=reason)


def _failure_event(agent_name: str, paper: PaperSummary, reason: str) -> TraceEvent:
    return TraceEvent(
        agent=agent_name,
        step="paper_failed",
        detail={"paper": paper.title or paper.checksum[:12], "error": reason},
    )
