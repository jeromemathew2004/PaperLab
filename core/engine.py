"""``RAGEngine`` -- the question-answering entry point, as ``core.ingestion`` is
the paper-ingestion one.

Deliberately thin. It holds a configured
:class:`~core.generation.base.PipelineStrategy` and forwards to it, which raises
a fair question: why does it exist at all, when the strategy already has the
method? Because *what depends on it* differs. The API, the evaluation harness and
the experiment runner all hold a ``RAGEngine``; nothing outside this module holds
a strategy. That indirection is what lets ``linear`` and ``agentic`` be swapped
by configuration without a single caller changing, and it is where the concerns
that belong to *running a pipeline* rather than *being one* accumulate:

- input validation, so both strategies inherit it rather than repeating it;
- and, from Phase 4, persisting the ``Query``/``Answer`` rows and the agent
  trace, which no strategy should know about.

**Resolved: how the lexical index stays current.** This module previously
recorded the decision as "the engine owns the refresh, triggered by ingestion
completing". The job queue invalidated that before it was implemented, which is
the good outcome of deferring it: ingestion now runs in an **RQ worker**, a
separate process sharing no memory with the API that answers queries. A worker
firing a refresh would rebuild an index inside itself and then exit, leaving the
API's index exactly as stale. There is no in-process event to hook because the
two events are not in one process.

Currency is therefore established by *asking* rather than by being told:
:class:`~core.retrieval.corpus.LexicalIndex` compares a cheap fingerprint of the
chunk table against the one its index was built from, and rebuilds only when
they differ. The engine holds no refresh responsibility at all, which is why
this class stayed thin. See :mod:`core.retrieval.corpus` for the trade-offs.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.generation.answer import Answer
from core.generation.base import PipelineStrategy
from core.parser.document import SectionKind

__all__ = ["RAGEngine"]


class RAGEngine:
    """Answers questions over the indexed corpus using a configured strategy.

    Args:
        strategy: The pipeline strategy to run. Built by hand today; resolved
            from YAML through :mod:`core.registry` once the pipeline builder
            exists (Phase 4).
    """

    def __init__(self, strategy: PipelineStrategy) -> None:
        self._strategy = strategy

    @property
    def strategy_name(self) -> str:
        """Which strategy is configured (``linear`` / ``agentic``)."""
        return self._strategy.name

    def ask(
        self,
        question: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Answer:
        """Answer ``question`` against the corpus.

        Args:
            question: The user's question, as asked.
            document_checksums: Restrict to these papers. ``None`` or empty
                searches all of them.
            sections: Restrict to these section kinds, same handling.

        Returns:
            An :class:`~core.generation.answer.Answer` carrying the text, its
            citations, both chunk lists and the exact prompt -- everything the
            evaluation harness needs to score the run afterwards.

        Raises:
            ValueError: If ``question`` is empty or whitespace-only. Checked here
                so every strategy inherits the same contract, and so a blank
                question costs nothing rather than a retrieval and a model call.
            core.llm.base.LLMUnavailableError: If the provider cannot serve the
                request.
        """
        if not question.strip():
            raise ValueError("Cannot answer an empty question.")
        return self._strategy.run(
            question,
            document_checksums=document_checksums,
            sections=sections,
        )
