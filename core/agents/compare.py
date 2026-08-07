"""The paper comparison crew: named papers in, a side-by-side comparison out.

Sibling to :mod:`core.agents.review`, and deliberately built from the same
pieces -- :func:`~core.agents.papers.research_papers` for the per-paper fan-out,
:func:`~core.agents.orchestrator.merge_passages` for fairness across them,
:class:`~core.agents.critique.CritiqueAgent` for the check,
:mod:`core.generation.citations` for resolving ``[n]`` markers. Two things differ,
and only two.

**Selection is the caller's, not a search.** A review discovers which papers a
topic is about; a comparison is handed the papers. That flips what a missing
paper means: a review legitimately finds three papers where five were allowed,
but a comparison asked for three specific papers and given two has answered a
question nobody asked. So an unresolvable id is an **error**, not a smaller
result.

**The axes are the ones the product asks for.** ``PRD.md`` §"Paper Comparison"
says "compare methods, results, and conclusions across papers", so those are the
fields, plus where the papers agree and disagree. They are fixed rather than
caller-supplied: a free-form axis list would be a second prompt-shaped input to
validate, and nothing in the product asks for one yet.

**Two papers is the minimum and it is enforced.** Comparing one paper with
itself is not a degraded comparison, it is a different operation, and the
synthesis prompt would have nothing to contrast.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from core.agents.critique import Critique, CritiqueAgent
from core.agents.orchestrator import Budget, merge_passages
from core.agents.papers import PaperContribution, as_finding, render_papers, research_papers
from core.agents.retrieval import RetrievalAgent
from core.agents.tools import PaperSummary
from core.db.unit_of_work import UnitOfWorkFactory
from core.generation.answer import Citation
from core.generation.citations import extract_citations, render_context
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = [
    "AGENT_NAME",
    "COMPARISON_PROMPT_ID",
    "DEFAULT_FOCUS",
    "DEFAULT_PASSAGES_PER_PAPER",
    "MIN_PAPERS",
    "ComparisonSynthesis",
    "PaperComparison",
    "PaperComparisonCrew",
    "UnknownPapersError",
]

AGENT_NAME = "comparison"
"""What this crew calls itself in a :class:`~core.trace.TraceEvent`."""

COMPARISON_PROMPT_ID = "comparison"

MIN_PAPERS = 2
"""Papers required for a comparison to mean anything."""

DEFAULT_PASSAGES_PER_PAPER = 3
"""Passages kept from each paper, matching the review's width.

A comparison is wide rather than deep for the same reason: the passages of every
paper share one prompt, and spending that context on one paper's best evidence
produces a well-supported description of the wrong thing.
"""

DEFAULT_FOCUS = "methods, results, and conclusions"
"""What each branch searches its paper for when the caller names no focus.

Taken from the sentence in ``PRD.md`` that defines the feature, so the default
comparison is the one the product describes. A caller who wants a narrower
comparison ("training data", "inference cost") passes it and every branch
retrieves against that instead.
"""

NO_PASSAGES_OVERVIEW = (
    "None of the selected papers yielded passages on this focus, so there is nothing to compare."
)
"""Returned when every branch came back empty.

A deterministic sentence rather than a model call, for the reason
:data:`~core.generation.linear.NO_CONTEXT_ANSWER` exists: with no passages the
prompt's rules can only produce a refusal, and asking a model for one invites it
to compare the papers from memory instead.
"""


class UnknownPapersError(LookupError):
    """One or more requested papers are not in the corpus.

    Carries the ids so the API can name them rather than reporting that
    "something" was missing.
    """

    def __init__(self, missing: Sequence[uuid.UUID]) -> None:
        self.missing = tuple(missing)
        listed = ", ".join(str(identifier) for identifier in self.missing)
        super().__init__(f"No indexed paper for id(s): {listed}.")


class ComparisonSynthesis(BaseModel):
    """The axes a comparison is written along.

    Field descriptions reach the model as the schema (see
    :meth:`~core.llm.base.LLMProvider.structured`), so they are prompt text.
    """

    overview: str = Field(
        description=(
            "A few sentences on what these papers are each about and how they relate, "
            "with inline [n] citations."
        )
    )
    methods: str = Field(
        default="",
        description=(
            "How the approaches differ on what the passages state: architecture, training "
            "data, scale. Name each paper and cite it. Say so plainly if a paper's "
            "passages do not describe its method."
        ),
    )
    results: str = Field(
        default="",
        description=(
            "What each paper reports and how the numbers compare, where the passages give "
            "them. Cite every figure. Do not compare numbers measured on different things."
        ),
    )
    conclusions: str = Field(
        default="",
        description=(
            "What each paper claims to have shown, and how those claims differ in scope or "
            "strength. Cite each."
        ),
    )
    agreements: list[str] = Field(
        default_factory=list,
        description=(
            "Points at least two of the papers agree on, one per item, citing both. Empty "
            "if the passages show no genuine agreement."
        ),
    )
    disagreements: list[str] = Field(
        default_factory=list,
        description=(
            "Points where the papers genuinely conflict, one per item, citing both sides. "
            "Empty is the correct and common answer -- papers addressing different problems "
            "are not disagreeing."
        ),
    )


@dataclass(frozen=True, slots=True)
class PaperComparison:
    """A side-by-side comparison of named papers, and the evidence behind it."""

    focus: str
    contributions: tuple[PaperContribution, ...]
    passages: tuple[SearchResult, ...]
    """The merged list that went into the prompt, in prompt order -- what the
    citations resolve against."""

    overview: str
    methods: str = ""
    results: str = ""
    conclusions: str = ""
    agreements: tuple[str, ...] = ()
    disagreements: tuple[str, ...] = ()
    citations: tuple[Citation, ...] = ()
    prompt: str = ""
    critique: Critique | None = None
    trace: tuple[TraceEvent, ...] = ()

    metadata: dict[str, str] = field(default_factory=dict)
    """Provenance -- prompt identity, paper and passage counts. Flat strings, as
    everywhere else destined for JSONB."""

    @property
    def papers(self) -> tuple[PaperSummary, ...]:
        """The papers compared, in the order the caller named them."""
        return tuple(contribution.paper for contribution in self.contributions)

    @property
    def partial(self) -> bool:
        """Whether any paper's branch failed outright.

        Surfaced so a comparison of two of three papers is not read as a
        comparison of two papers.
        """
        return any(contribution.error is not None for contribution in self.contributions)

    def to_payload(self) -> dict[str, Any]:
        """Render the comparison as the document a job stores and an API returns.

        Defined here rather than in the API layer for the reason
        :meth:`~core.agents.review.LiteratureReview.to_payload` is: a worker
        writes it and the API only reads it back, ``core`` cannot import ``api``,
        and two serialisations of one document drift the moment an axis is added.

        Passages are deliberately not included -- they are large and already
        reachable through the papers and their chunks.
        """
        return {
            "focus": self.focus,
            "overview": self.overview,
            "methods": self.methods,
            "results": self.results,
            "conclusions": self.conclusions,
            "agreements": list(self.agreements),
            "disagreements": list(self.disagreements),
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


class PaperComparisonCrew:
    """Researches each named paper and writes a side-by-side comparison.

    Args:
        retrieval: The specialist run once per paper. One instance is reused
            across branches; it holds no per-run state.
        provider: The LLM provider that synthesises. Structured output, so the
            axes come back as a validated shape rather than prose to parse.
        unit_of_work: Opens the transaction paper metadata is read in.
        critique: Optional reviewer. ``None`` skips it.
        prompt: ``None`` loads ``prompts/comparison.yaml``.
        budget: Per-run limits, shared with the orchestrator's.
        passages_per_paper: Passages kept from each paper.

    Raises:
        ValueError: If ``passages_per_paper`` is less than 1.
        core.generation.prompts.PromptError: If the prompt file is missing or
            malformed.
    """

    def __init__(
        self,
        retrieval: RetrievalAgent,
        provider: LLMProvider,
        unit_of_work: UnitOfWorkFactory,
        *,
        critique: CritiqueAgent | None = None,
        prompt: Prompt | None = None,
        budget: Budget | None = None,
        passages_per_paper: int = DEFAULT_PASSAGES_PER_PAPER,
    ) -> None:
        if passages_per_paper < 1:
            raise ValueError(f"passages_per_paper must be at least 1; got {passages_per_paper}.")
        self._retrieval = retrieval
        self._provider = provider
        self._unit_of_work = unit_of_work
        self._critique = critique
        self._prompt = prompt if prompt is not None else load_prompt(COMPARISON_PROMPT_ID)
        self._budget = budget if budget is not None else Budget()
        self._passages_per_paper = passages_per_paper

    @property
    def prompt(self) -> Prompt:
        """The prompt in use, so a run can record its id and version."""
        return self._prompt

    def run(self, paper_ids: Sequence[uuid.UUID], *, focus: str | None = None) -> PaperComparison:
        """Compare the named papers.

        Args:
            paper_ids: The papers to compare, in the order they should appear.
                Duplicates are collapsed, keeping first position.
            focus: What to compare them on. ``None`` uses :data:`DEFAULT_FOCUS`.

        Returns:
            A :class:`PaperComparison`.

        Raises:
            ValueError: If fewer than :data:`MIN_PAPERS` distinct ids are given,
                or ``focus`` is given but whitespace-only.
            UnknownPapersError: If any id names no indexed paper. Unlike a
                review, a comparison cannot quietly drop a paper the caller
                explicitly asked for -- see the module docstring.
            core.llm.base.LLMUnavailableError: If the provider cannot serve.
        """
        if focus is not None and not focus.strip():
            raise ValueError("Cannot compare on an empty focus.")
        requested = _deduplicate(paper_ids)
        if len(requested) < MIN_PAPERS:
            raise ValueError(
                f"A comparison needs at least {MIN_PAPERS} distinct papers; got {len(requested)}."
            )

        resolved_focus = focus.strip() if focus else DEFAULT_FOCUS
        deadline = time.monotonic() + self._budget.max_wall_seconds
        trace: list[TraceEvent] = []

        papers = self._resolve(requested, trace)
        contributions = research_papers(
            self._retrieval,
            resolved_focus,
            papers,
            deadline=deadline,
            passages_per_paper=self._passages_per_paper,
            agent_name=AGENT_NAME,
            trace=trace,
        )
        merged = merge_passages(
            [as_finding(contribution) for contribution in contributions],
            len(papers) * self._passages_per_paper,
        )
        return self._synthesize(resolved_focus, contributions, merged, deadline, trace)

    def _resolve(
        self, paper_ids: Sequence[uuid.UUID], trace: list[TraceEvent]
    ) -> tuple[PaperSummary, ...]:
        """Look the requested papers up, refusing to proceed without all of them."""
        with self._unit_of_work() as uow:
            rows = {identifier: uow.papers.get(identifier) for identifier in paper_ids}
            found = {
                identifier: PaperSummary(
                    checksum=paper.checksum,
                    title=paper.title,
                    authors=tuple(paper.authors),
                    year=paper.year,
                    doi=paper.doi,
                    abstract=paper.abstract,
                    page_count=paper.page_count,
                )
                for identifier, paper in rows.items()
                if paper is not None
            }
        missing = [identifier for identifier in paper_ids if identifier not in found]
        if missing:
            raise UnknownPapersError(missing)

        papers = tuple(found[identifier] for identifier in paper_ids)
        trace.append(
            TraceEvent(
                agent=AGENT_NAME,
                step="select",
                detail={
                    "papers": str(len(papers)),
                    "titles": " | ".join(paper.title or "(untitled)" for paper in papers),
                },
            )
        )
        return papers

    def _synthesize(
        self,
        focus: str,
        contributions: Sequence[PaperContribution],
        merged: Sequence[SearchResult],
        deadline: float,
        trace: list[TraceEvent],
    ) -> PaperComparison:
        """Write the comparison, then resolve its citations and optionally check it."""
        ordered = tuple(merged)
        if not ordered:
            trace.append(
                TraceEvent(
                    agent=AGENT_NAME,
                    step="synthesize",
                    detail={"passages": "0", "model_call": "false"},
                )
            )
            return PaperComparison(
                focus=focus,
                contributions=tuple(contributions),
                passages=(),
                overview=NO_PASSAGES_OVERVIEW,
                trace=tuple(trace),
                metadata={"papers": str(len(contributions)), "model_call": "false"},
            )

        rendered = self._prompt.render(
            papers=render_papers(contributions),
            context=render_context(ordered),
            focus=focus,
        )
        synthesis = self._provider.structured(
            rendered, ComparisonSynthesis, system=self._prompt.system
        )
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
                    "agreements": str(len(synthesis.agreements)),
                    "disagreements": str(len(synthesis.disagreements)),
                },
            )
        )

        critique = self._review(focus, synthesis, ordered, deadline, trace)
        return PaperComparison(
            focus=focus,
            contributions=tuple(contributions),
            passages=ordered,
            overview=synthesis.overview,
            methods=synthesis.methods,
            results=synthesis.results,
            conclusions=synthesis.conclusions,
            agreements=tuple(synthesis.agreements),
            disagreements=tuple(synthesis.disagreements),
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
        focus: str,
        synthesis: ComparisonSynthesis,
        passages: Sequence[SearchResult],
        deadline: float,
        trace: list[TraceEvent],
    ) -> Critique | None:
        """Check the written comparison, unless there is no critic or no time left."""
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
        critique = self._critique.run(focus, _all_text(synthesis), passages)
        trace.extend(critique.trace)
        return critique


def _all_text(synthesis: ComparisonSynthesis) -> str:
    """Every written field, joined, so citations resolve across all of them.

    A marker in ``disagreements`` is as much a citation as one in ``overview``;
    scanning only the prose fields would drop the evidence for exactly the claims
    a reader is most likely to check.
    """
    return "\n".join(
        [
            synthesis.overview,
            synthesis.methods,
            synthesis.results,
            synthesis.conclusions,
            *synthesis.agreements,
            *synthesis.disagreements,
        ]
    )


def _deduplicate(paper_ids: Sequence[uuid.UUID]) -> tuple[uuid.UUID, ...]:
    """Collapse repeats, keeping first position.

    A caller naming the same paper twice means one paper, not a comparison of it
    with itself -- and the duplicate would otherwise take a share of the passage
    budget away from a paper that is genuinely being compared.
    """
    seen: list[uuid.UUID] = []
    for identifier in paper_ids:
        if identifier not in seen:
            seen.append(identifier)
    return tuple(seen)
