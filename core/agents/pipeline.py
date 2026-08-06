"""``agentic`` -- the multi-agent strategy, behind the same interface as ``linear``.

A thin adapter, and thin on purpose: it turns a
:class:`~core.agents.orchestrator.ResearchResult` into the
:class:`~core.generation.answer.Answer` every caller already consumes, so the
API, the CLI and the evaluation harness switch strategies by name and change
nothing else. That is the mechanism behind ADR-0010's central claim -- that
"do the agents actually help?" is measurable rather than asserted -- and it only
holds if both strategies are genuinely interchangeable at this seam.

**It lives under ``core/agents/`` rather than beside ``linear`` in
``core/generation/``**, which keeps the dependency one-way: the generation
package knows nothing about agents, so the triage order's last resort (ship
``linear`` only, carry ``agentic`` as future work) stays a matter of not
importing this module.

**The two chunk lists are mapped, not invented.**
:attr:`~core.generation.answer.Answer.retrieved_chunks` is everything the run
found across all its sub-tasks and attempts;
:attr:`~core.generation.answer.Answer.reranked_chunks` is the merged subset that
actually reached the prompt. That preserves what those fields are *for* -- asking
whether the final selection buried something the run had already found -- across
a shape they were designed for a single retrieval of.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.agents.orchestrator import ResearchOrchestrator
from core.agents.state import Finding
from core.generation.answer import Answer
from core.generation.base import PipelineStrategy
from core.parser.document import SectionKind
from core.registry import register
from core.retrieval.vector_store.base import SearchResult

__all__ = ["AgenticPipeline"]


@register("pipeline", "agentic")
class AgenticPipeline(PipelineStrategy):
    """Answers a question by orchestrating specialist agents over the corpus.

    Args:
        orchestrator: The configured run. Everything selectable -- which agents,
            what budget, how wide the fan-out -- is configured there, so this
            class has nothing to configure of its own.
    """

    def __init__(self, orchestrator: ResearchOrchestrator) -> None:
        self._orchestrator = orchestrator

    @property
    def name(self) -> str:
        """The registry name: ``agentic``."""
        return "agentic"

    def run(
        self,
        question: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Answer:
        """Research, answer and cite. See :meth:`PipelineStrategy.run`."""
        if not question.strip():
            raise ValueError("Cannot answer an empty question.")
        result = self._orchestrator.run(
            question,
            document_checksums=document_checksums,
            sections=sections,
        )
        critique = result.critique
        metadata = {
            "pipeline": self.name,
            "tasks": str(len(result.tasks)),
            "plan": " | ".join(result.tasks),
            "findings": str(len(result.findings)),
            "partial": str(result.partial).lower(),
            "max_tasks": str(self._orchestrator.budget.max_tasks),
            "max_wall_seconds": str(self._orchestrator.budget.max_wall_seconds),
        }
        if critique is not None:
            metadata["critique_supported"] = str(critique.supported).lower()
            metadata["unsupported_claims"] = str(len(critique.unsupported_claims))
        return Answer(
            question=question,
            text=result.text,
            citations=result.citations,
            retrieved_chunks=_all_found(result.findings),
            reranked_chunks=result.passages,
            final_prompt=result.prompt,
            trace=result.trace,
            metadata=metadata,
        )


def _all_found(findings: Sequence[Finding]) -> tuple[SearchResult, ...]:
    """Every passage any sub-task found, deduplicated, in the order found.

    The agentic analogue of ``retrieved_chunks``: a run has several retrievals
    rather than one, so "what retrieval returned" is their union. Deduplicated
    by chunk id because two sub-tasks finding the same passage is a sign the
    decomposition overlapped, not evidence of two results.
    """
    found: list[SearchResult] = []
    seen: set[str] = set()
    for finding in findings:
        for result in finding.passages:
            if result.chunk.id in seen:
                continue
            seen.add(result.chunk.id)
            found.append(result)
    return tuple(found)
