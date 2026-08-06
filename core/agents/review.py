"""The literature review crew: one topic in, a synthesis across papers out.

**Configuration of the Day-14 topology, not new machinery** -- which is why this
was budgeted at one day rather than two. It reuses
:class:`~core.agents.retrieval.RetrievalAgent` unchanged, reuses
:class:`~core.agents.critique.CritiqueAgent` unchanged, reuses
:func:`~core.agents.orchestrator.merge_passages`, and reuses the same
:class:`~core.agents.orchestrator.Budget`. What is new here is the *shape* of
the fan-out and of the output, and only that.

**The fan-out is per paper, not per sub-question.** That is the whole difference
from :class:`~core.agents.orchestrator.ResearchOrchestrator`. A review's job is
to say what *each* paper contributes and then where they agree and disagree, so
each branch is a retrieval agent restricted to one paper by its checksum. Fanning
out by sub-question instead would return the best passages *overall*, which is
systematically the strongest one or two papers -- and a "review" that quotes two
of five papers has answered a different question than the one asked.

**It is a separate class rather than a mode on the orchestrator.** The
orchestrator's contract is "answer a question"; this one's is "describe a body of
work". They differ in what they select, how they fan out, and what they return.
A flag switching between them would be two implementations sharing a name.

**The output is structured, and citations are resolved across every field.** The
model writes ``[n]`` markers inside the summary, the findings, the
contradictions and the methodology comparison alike, and they resolve against
the one merged passage list by exactly the mechanism
:mod:`core.generation.citations` uses everywhere else. Nothing about a review
makes a citation less checkable than one in an answer.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from core.agents.critique import Critique, CritiqueAgent
from core.agents.orchestrator import Budget, merge_passages
from core.agents.retrieval import RetrievalAgent
from core.agents.state import Finding
from core.agents.tools import PaperSummary, search_papers
from core.db.unit_of_work import UnitOfWorkFactory
from core.generation.answer import Citation
from core.generation.citations import extract_citations, render_context
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider, LLMUnavailableError
from core.retrieval.base import Retriever
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = [
    "AGENT_NAME",
    "DEFAULT_MAX_PAPERS",
    "DEFAULT_PASSAGES_PER_PAPER",
    "REVIEW_PROMPT_ID",
    "LiteratureReview",
    "LiteratureReviewCrew",
    "PaperContribution",
    "ReviewSynthesis",
]

AGENT_NAME = "review"
"""What this crew calls itself in a :class:`~core.trace.TraceEvent`."""

REVIEW_PROMPT_ID = "literature_review"

DEFAULT_MAX_PAPERS = 5
"""Papers a review covers when a caller does not say.

Each one costs a full retrieval agent, and all of their passages share one
synthesis prompt -- so this is bounded by context as much as by time. Five
papers at :data:`DEFAULT_PASSAGES_PER_PAPER` passages each is already a large
prompt for a small local model.
"""

DEFAULT_PASSAGES_PER_PAPER = 3
"""Passages kept from each paper.

Deliberately smaller than the QA path's five. A review is wide rather than deep:
covering five papers shallowly is the point, and spending the same context on
one paper's five best passages would produce a very well-supported answer about
the wrong thing.
"""

NO_PAPERS_SUMMARY = "No indexed papers matched this topic, so there is nothing to review."
"""Returned when selection finds nothing.

A deterministic sentence rather than a model call, for the reason
:data:`~core.generation.linear.NO_CONTEXT_ANSWER` exists: with no passages the
prompt's own rules can only produce a refusal, and asking a small model for one
invites it to review the literature from memory instead.
"""


class ReviewSynthesis(BaseModel):
    """The sections a review is made of.

    Field descriptions reach the model as the schema (see
    :meth:`~core.llm.base.LLMProvider.structured`), so they are prompt text.
    """

    summary: str = Field(
        description=(
            "A few sentences on what this body of work is about and what it collectively "
            "establishes, with inline [n] citations."
        )
    )
    common_findings: list[str] = Field(
        default_factory=list,
        description=(
            "Points at least two of the papers agree on, one per item, each citing the "
            "passages from both. Empty if the passages show no genuine agreement."
        ),
    )
    contradictions: list[str] = Field(
        default_factory=list,
        description=(
            "Points where the papers genuinely conflict, one per item, citing both sides. "
            "Empty is the correct and common answer -- papers on different problems are "
            "not contradicting each other."
        ),
    )
    methodology_comparison: str = Field(
        default="",
        description=(
            "How the approaches differ on what the passages actually state: architecture, "
            "data, evaluation, scale. Cite each comparison."
        ),
    )


@dataclass(frozen=True, slots=True)
class PaperContribution:
    """What one paper contributed to the review."""

    paper: PaperSummary
    passages: tuple[SearchResult, ...]
    sufficient: bool
    """Whether the retrieval agent judged this paper's passages adequate for the
    topic. ``False`` is informative rather than fatal: a paper that turned out to
    have little to say on the topic still belongs in the record of what was
    searched."""

    error: str | None = None
    """Why this paper contributed nothing, when its branch failed."""


@dataclass(frozen=True, slots=True)
class LiteratureReview:
    """A synthesis across several papers, and the evidence behind it."""

    topic: str
    contributions: tuple[PaperContribution, ...]
    passages: tuple[SearchResult, ...]
    """The merged list that went into the prompt, in prompt order -- what the
    citations resolve against."""

    summary: str
    common_findings: tuple[str, ...] = ()
    contradictions: tuple[str, ...] = ()
    methodology_comparison: str = ""
    citations: tuple[Citation, ...] = ()
    prompt: str = ""
    critique: Critique | None = None
    trace: tuple[TraceEvent, ...] = ()

    metadata: dict[str, str] = field(default_factory=dict)
    """Provenance -- prompt identity, paper and passage counts. Flat strings, as
    everywhere else that is destined for JSONB."""

    @property
    def papers(self) -> tuple[PaperSummary, ...]:
        """The papers reviewed, in selection order."""
        return tuple(contribution.paper for contribution in self.contributions)

    @property
    def partial(self) -> bool:
        """Whether any paper's branch failed outright.

        Surfaced so a review covering three of five papers is not read as a
        review of three papers.
        """
        return any(contribution.error is not None for contribution in self.contributions)

    def to_payload(self) -> dict[str, Any]:
        """Render the review as the document a job stores and an API returns.

        Defined here rather than in the API layer because a worker writes it and
        the API only reads it back -- ``core`` cannot import ``api``, and two
        serialisations of one document would drift the moment a section is
        added. The API's response model validates this shape rather than
        rebuilding it.

        Passages are deliberately *not* included: they are large, they are
        already reachable through the papers and their chunks, and a review
        stored with its full evidence would be several times the size of the
        thing anyone reads.
        """
        return {
            "topic": self.topic,
            "summary": self.summary,
            "common_findings": list(self.common_findings),
            "contradictions": list(self.contradictions),
            "methodology_comparison": self.methodology_comparison,
            "partial": self.partial,
            "papers": [
                {
                    "checksum": contribution.paper.checksum,
                    "title": contribution.paper.title,
                    "authors": list(contribution.paper.authors),
                    "year": contribution.paper.year,
                    "passages_used": len(contribution.passages),
                    "sufficient": contribution.sufficient,
                    "error": contribution.error,
                }
                for contribution in self.contributions
            ],
            "citations": [
                {
                    "marker": citation.marker,
                    "chunk_id": citation.chunk.id,
                    "document_checksum": citation.document_checksum,
                    "page_number": citation.page_number,
                    "section": citation.chunk.section.value,
                    "text": citation.chunk.text,
                }
                for citation in self.citations
            ],
            "critique": (
                None
                if self.critique is None
                else {
                    "supported": self.critique.supported,
                    "unsupported_claims": list(self.critique.unsupported_claims),
                    "invented_markers": list(self.critique.invented_markers),
                }
            ),
        }


class LiteratureReviewCrew:
    """Selects papers on a topic, researches each, and synthesises across them.

    Args:
        retrieval: The specialist run once per selected paper. One instance is
            reused across branches; it holds no per-run state.
        provider: The LLM provider that synthesises. Structured output, so the
            sections come back as a validated shape rather than prose to parse.
        retriever: Used by :func:`~core.agents.tools.search_papers` to choose
            which papers the topic is about.
        unit_of_work: Opens the transaction paper metadata is read in.
        critique: Optional reviewer. ``None`` skips it, the same cut the triage
            order makes first.
        prompt: ``None`` loads ``prompts/literature_review.yaml``.
        budget: Per-run limits, shared with the orchestrator's.
        max_papers: Papers to cover.
        passages_per_paper: Passages kept from each.

    Raises:
        ValueError: If ``max_papers`` or ``passages_per_paper`` is less than 1.
        core.generation.prompts.PromptError: If the prompt file is missing or
            malformed.
    """

    def __init__(
        self,
        retrieval: RetrievalAgent,
        provider: LLMProvider,
        retriever: Retriever,
        unit_of_work: UnitOfWorkFactory,
        *,
        critique: CritiqueAgent | None = None,
        prompt: Prompt | None = None,
        budget: Budget | None = None,
        max_papers: int = DEFAULT_MAX_PAPERS,
        passages_per_paper: int = DEFAULT_PASSAGES_PER_PAPER,
    ) -> None:
        if max_papers < 1:
            raise ValueError(f"max_papers must be at least 1; got {max_papers}.")
        if passages_per_paper < 1:
            raise ValueError(f"passages_per_paper must be at least 1; got {passages_per_paper}.")
        self._retrieval = retrieval
        self._provider = provider
        self._retriever = retriever
        self._unit_of_work = unit_of_work
        self._critique = critique
        self._prompt = prompt if prompt is not None else load_prompt(REVIEW_PROMPT_ID)
        self._budget = budget if budget is not None else Budget()
        self._max_papers = max_papers
        self._passages_per_paper = passages_per_paper

    @property
    def prompt(self) -> Prompt:
        """The prompt in use, so a run can record its id and version."""
        return self._prompt

    def run(self, topic: str) -> LiteratureReview:
        """Produce a review of the indexed literature on ``topic``.

        Args:
            topic: What the review is about, in the user's words.

        Returns:
            A :class:`LiteratureReview`. Finding no papers is a normal outcome
            carrying :data:`NO_PAPERS_SUMMARY`, not an error -- a review of an
            empty corpus is a result the evaluation harness can score.

        Raises:
            ValueError: If ``topic`` is empty or whitespace-only.
            core.llm.base.LLMUnavailableError: If the provider cannot serve.
                Not caught: synthesis needs it, so an unreachable backend is a
                failed run rather than a partial one.
        """
        if not topic.strip():
            raise ValueError("Cannot review an empty topic.")

        deadline = time.monotonic() + self._budget.max_wall_seconds
        trace: list[TraceEvent] = []

        papers = self._select(topic, trace)
        if not papers:
            return LiteratureReview(
                topic=topic,
                contributions=(),
                passages=(),
                summary=NO_PAPERS_SUMMARY,
                trace=tuple(trace),
                metadata={"papers": "0", "model_call": "false"},
            )

        contributions = self._research(topic, papers, deadline, trace)
        merged = merge_passages(
            [_as_finding(contribution) for contribution in contributions],
            self._max_papers * self._passages_per_paper,
        )
        return self._synthesize(topic, contributions, merged, deadline, trace)

    def _select(self, topic: str, trace: list[TraceEvent]) -> tuple[PaperSummary, ...]:
        """Choose which papers the topic is about.

        Deliberately *retrieval*-based rather than a model call
        (:func:`~core.agents.tools.search_papers`): asking a model which papers
        are relevant would have it choose from titles it was shown, while the
        corpus is searched by the same engine the review's evidence comes from.
        """
        papers = search_papers(
            self._retriever,
            self._unit_of_work,
            topic,
            limit=self._max_papers,
        )
        trace.append(
            TraceEvent(
                agent=AGENT_NAME,
                step="select",
                detail={
                    "topic": topic,
                    "papers": str(len(papers)),
                    "titles": " | ".join(paper.title or "(untitled)" for paper in papers),
                },
            )
        )
        return papers

    def _research(
        self,
        topic: str,
        papers: Sequence[PaperSummary],
        deadline: float,
        trace: list[TraceEvent],
    ) -> tuple[PaperContribution, ...]:
        """Run one retrieval agent per paper, restricted to that paper."""
        contributions: list[PaperContribution] = []
        for paper in papers:
            if time.monotonic() > deadline:
                contributions.append(
                    _failed(paper, "The run's time budget was spent before this paper.")
                )
                trace.append(_failure_event(paper, "budget"))
                continue
            try:
                finding = self._retrieval.run(topic, document_checksums=[paper.checksum])
            except LLMUnavailableError:
                # Synthesis needs the same provider; a run that swallowed this
                # would review the literature from nothing.
                raise
            except Exception as error:  # noqa: BLE001 - one paper must not lose the rest
                contributions.append(_failed(paper, f"{type(error).__name__}: {error}"))
                trace.append(_failure_event(paper, type(error).__name__))
                continue
            contributions.append(
                PaperContribution(
                    paper=paper,
                    passages=finding.passages[: self._passages_per_paper],
                    sufficient=finding.sufficient,
                )
            )
            trace.extend(finding.trace)
        return tuple(contributions)

    def _synthesize(
        self,
        topic: str,
        contributions: Sequence[PaperContribution],
        merged: Sequence[SearchResult],
        deadline: float,
        trace: list[TraceEvent],
    ) -> LiteratureReview:
        """Write the review, then resolve its citations and optionally check it."""
        ordered = tuple(merged)
        if not ordered:
            trace.append(
                TraceEvent(
                    agent=AGENT_NAME,
                    step="synthesize",
                    detail={"passages": "0", "model_call": "false"},
                )
            )
            return LiteratureReview(
                topic=topic,
                contributions=tuple(contributions),
                passages=(),
                summary=NO_PAPERS_SUMMARY,
                trace=tuple(trace),
                metadata={"papers": str(len(contributions)), "model_call": "false"},
            )

        rendered = self._prompt.render(
            papers=_render_papers(contributions),
            context=render_context(ordered),
            topic=topic,
        )
        synthesis = self._provider.structured(rendered, ReviewSynthesis, system=self._prompt.system)
        citations = extract_citations(_all_text(synthesis), ordered)
        trace.append(
            TraceEvent(
                agent=AGENT_NAME,
                step="synthesize",
                detail={
                    "passages": str(len(ordered)),
                    "model_call": "true",
                    "prompt": self._prompt.identity,
                    "citations": str(len(citations)),
                    "common_findings": str(len(synthesis.common_findings)),
                    "contradictions": str(len(synthesis.contradictions)),
                },
            )
        )

        critique = self._review(topic, synthesis, ordered, deadline, trace)
        return LiteratureReview(
            topic=topic,
            contributions=tuple(contributions),
            passages=ordered,
            summary=synthesis.summary,
            common_findings=tuple(synthesis.common_findings),
            contradictions=tuple(synthesis.contradictions),
            methodology_comparison=synthesis.methodology_comparison,
            citations=citations,
            prompt=rendered,
            critique=critique,
            trace=tuple(trace),
            metadata={
                "papers": str(len(contributions)),
                "passages": str(len(ordered)),
                "prompt": self._prompt.identity,
                "model": self._provider.model_id,
            },
        )

    def _review(
        self,
        topic: str,
        synthesis: ReviewSynthesis,
        passages: Sequence[SearchResult],
        deadline: float,
        trace: list[TraceEvent],
    ) -> Critique | None:
        """Check the written review, unless there is no critic or no time left."""
        if self._critique is None:
            return None
        if time.monotonic() > deadline:
            trace.append(
                TraceEvent(
                    agent=AGENT_NAME,
                    step="critique_skipped",
                    detail={"reason": "The run's time budget was spent."},
                )
            )
            return None
        critique = self._critique.run(topic, _all_text(synthesis), passages)
        trace.extend(critique.trace)
        return critique


def _all_text(synthesis: ReviewSynthesis) -> str:
    """Every written field, joined, so citations resolve across all of them.

    A marker in ``contradictions`` is as much a citation as one in ``summary``;
    scanning only the prose fields would silently drop the evidence for exactly
    the claims a reader is most likely to check.
    """
    return "\n".join(
        [
            synthesis.summary,
            *synthesis.common_findings,
            *synthesis.contradictions,
            synthesis.methodology_comparison,
        ]
    )


def _render_papers(contributions: Sequence[PaperContribution]) -> str:
    """Label the papers so the model can attribute a claim to the right one."""
    lines = []
    for position, contribution in enumerate(contributions, start=1):
        paper = contribution.paper
        authors = ", ".join(paper.authors[:3]) or "unknown authors"
        year = paper.year or "n.d."
        lines.append(f"{position}. {paper.title or '(untitled)'} — {authors}, {year}")
    return "\n".join(lines)


def _as_finding(contribution: PaperContribution) -> Finding:
    """Adapt a contribution for :func:`~core.agents.orchestrator.merge_passages`.

    Reusing that function is what keeps one definition of "interleave several
    sources fairly" in the codebase -- here it means every *paper* is
    represented in the prompt rather than every sub-question, which is the same
    fairness property applied to a different axis.
    """
    return Finding(
        task=contribution.paper.checksum,
        queries=(),
        passages=contribution.passages,
        sufficient=contribution.sufficient,
        error=contribution.error,
    )


def _failed(paper: PaperSummary, reason: str) -> PaperContribution:
    """The contribution of a paper whose branch produced nothing."""
    return PaperContribution(paper=paper, passages=(), sufficient=False, error=reason)


def _failure_event(paper: PaperSummary, reason: str) -> TraceEvent:
    return TraceEvent(
        agent=AGENT_NAME,
        step="paper_failed",
        detail={"paper": paper.title or paper.checksum[:12], "error": reason},
    )
