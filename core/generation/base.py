"""The pipeline-strategy interface: one question in, one :class:`Answer` out.

Two strategies ship in v1 and both are registered, config-selectable, and
measured against each other (ADR-0010): ``linear`` (retrieve → rerank →
generate → cite) and ``agentic`` (supervisor → orchestrator → specialists).
Keeping ``linear`` as a first-class strategy rather than a legacy path is what
lets the evaluation harness answer whether the agents actually help -- a claim
the project makes and therefore has to be able to test. It is also the
known-good fallback if agent work slips (see the triage order in
``docs/build-plan.md``).

The interface is deliberately narrow. Everything that differs between the two --
how many model calls, whether tools are used, how state is carried -- is
implementation. What they share is that a question and optional corpus filters
go in, and an :class:`~core.generation.answer.Answer` carrying its own audit
trail comes out. A wider interface would leak the agentic shape into the linear
one and stop them being comparable.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from core.generation.answer import Answer
from core.parser.document import SectionKind

__all__ = ["PipelineStrategy"]


class PipelineStrategy(ABC):
    """Produces a cited answer to a question over the indexed corpus."""

    @property
    @abstractmethod
    def name(self) -> str:
        """The registry name this strategy is configured by (``linear``).

        Recorded in :attr:`~core.generation.answer.Answer.metadata`, so a stored
        answer says which strategy produced it -- without that, a linear-versus-
        agentic comparison cannot be reconstructed from results alone.
        """

    @abstractmethod
    def run(
        self,
        question: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Answer:
        """Answer ``question`` against the corpus.

        Args:
            question: The user's question, as asked.
            document_checksums: Restrict retrieval to these papers. ``None`` or
                empty searches all of them, matching
                :meth:`~core.retrieval.base.Retriever.retrieve`.
            sections: Restrict retrieval to these section kinds, same handling.

        Returns:
            An :class:`~core.generation.answer.Answer`. Retrieving nothing is a
            normal outcome, not an error: the answer says so and carries empty
            chunk lists, which is a result the evaluation harness can score.

        Raises:
            ValueError: If ``question`` is empty or whitespace-only.
            core.llm.base.LLMUnavailableError: If the configured provider cannot
                serve the request.
        """
