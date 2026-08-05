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
- the corpus refresh described below;
- and, from Phase 4, persisting the ``Query``/``Answer`` rows and the agent
  trace, which no strategy should know about.

**Known gap: the lexical index does not observe ingestion.**
:class:`~core.retrieval.bm25.BM25Retriever` builds its index in ``__init__`` from
a fixed chunk sequence and holds it in process memory. Ingestion writes to
Postgres and the vector store only, so a paper uploaded afterwards is invisible
to BM25 until the retriever is rebuilt. Dense retrieval is unaffected -- Chroma
is queried at request time, so it sees new vectors immediately -- which makes the
failure quiet rather than loud: a ``hybrid`` query after an upload still returns
results, just without the lexical half contributing for the new paper.

Nothing is bitten today, because every caller (tests, benchmarks, experiments)
constructs its retriever *after* ingesting a fixed corpus. A long-lived API
process holding an engine across uploads would be. **Decision: the engine owns
the refresh, triggered by ingestion completing, rebuilding from the chunk
repository.** It is deliberately not implemented here: the trigger is the upload
endpoint, which does not exist until Days 15-16, and a refresh hook with no
caller is machinery written against a guess about its own call site. See
``docs/build-plan.md`` for the fuller note.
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
