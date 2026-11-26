"""What a pipeline returns: an answer, its citations, and its own audit trail.

:class:`Answer` carries more than the text a user reads, and the extra fields are
requirements rather than logging polish. ``retrieved_chunks``,
``reranked_chunks`` and ``final_prompt`` are what make Faithfulness and Context
Precision/Recall computable after the fact (``PRD.md`` §12): a judge scoring
whether an answer is grounded needs the exact context the model saw, and
reconstructing it later from a config is guesswork the moment retrieval is
non-deterministic or a prompt version changes.

Keeping *both* chunk lists is what makes reranking measurable. With only the
final list there is no way to ask whether reranking helped -- the question
"did the reranker promote something retrieval buried?" needs the before and the
after, and that comparison is one of the project's stated experiments.

Frozen dataclasses rather than Pydantic models: these are internal pipeline
types, not process edges (``docs/adr/0007-pydantic-at-the-edges.md``). The API
layer converts them to response models at its own boundary.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from core.chunking.chunk import Chunk
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = ["Answer", "Citation"]


@dataclass(frozen=True, slots=True)
class Citation:
    """One inline citation, resolved back to the chunk it points at.

    The generator is asked to cite numbered passages as ``[1]``, ``[2]``; this is
    the resolved form of one such marker, produced only when the number names a
    passage that was actually in the prompt. A marker the model invented resolves
    to nothing and never becomes a ``Citation`` -- which is what keeps a
    hallucinated reference out of the reference list rather than pointing it at
    an arbitrary chunk.
    """

    marker: int
    """The number as it appears in the answer text, 1-based."""

    chunk: Chunk
    """The cited passage. Page, section and source paper travel with it, so
    rendering a reference list needs no database round trip."""

    @property
    def page_number(self) -> int:
        """The page a reader should be sent to."""
        return self.chunk.page_number

    @property
    def document_checksum(self) -> str:
        """Identifies the source paper; the API joins this to a ``Paper`` row."""
        return self.chunk.document_checksum


@dataclass(frozen=True, slots=True)
class Answer:
    """A generated answer together with everything needed to evaluate it."""

    question: str
    text: str
    citations: tuple[Citation, ...] = ()
    """Citations in order of first appearance in :attr:`text`, deduplicated.
    Empty when the model cited nothing, which is a real outcome worth recording
    rather than an error -- an uncited answer is exactly what a Faithfulness
    metric should score badly."""

    retrieved_chunks: tuple[SearchResult, ...] = ()
    """What retrieval returned, in its order, before reranking."""

    reranked_chunks: tuple[SearchResult, ...] = ()
    """What actually went into the prompt, in prompt order. Equal to a prefix of
    :attr:`retrieved_chunks` when no reranker is configured."""

    final_prompt: str = ""
    """The exact user-side prompt sent to the model, chunks and all."""

    trace: tuple[TraceEvent, ...] = ()
    """Every step a multi-turn run took. Empty for the linear pipeline, which
    needs none: one model call means :attr:`final_prompt` already *is* the
    record of what the model saw. An agentic run has no single prompt, so this
    is its equivalent -- and without it Faithfulness over such a run is not
    computable (``docs/adr/0010-multi-agent-architecture.md``)."""

    metadata: dict[str, str] = field(default_factory=dict)
    """Provenance of the run -- pipeline strategy, provider, model, prompt
    id/version. Strings only, because this is destined for a JSONB column and an
    evaluation config hash, and both want a flat, stable, comparable shape."""

    @property
    def is_grounded(self) -> bool:
        """Whether the answer cited anything at all.

        A cheap, deterministic precondition rather than a quality measure -- real
        Faithfulness needs an LLM judge (``PRD.md`` §12). But an answer citing
        nothing cannot be grounded regardless of what a judge would say, so this
        catches the worst case without a model call.
        """
        return bool(self.citations)
