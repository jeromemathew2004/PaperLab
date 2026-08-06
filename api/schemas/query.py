"""Asking a question, and the cited answer that comes back."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from core.generation.answer import Answer, Citation
from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = [
    "CitationResponse",
    "QueryRequest",
    "QueryResponse",
    "RetrievedChunkResponse",
    "TraceEventResponse",
]


class QueryRequest(BaseModel):
    """A question, optionally narrowed to part of the corpus."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(
        min_length=1,
        max_length=2000,
        description="The question, in the user's own words.",
    )
    document_checksums: list[str] | None = Field(
        default=None,
        description="Restrict retrieval to these papers. Omitted or empty searches all.",
    )
    sections: list[SectionKind] | None = Field(
        default=None,
        description="Restrict retrieval to these section kinds, same handling.",
    )
    stream: bool = Field(
        default=False,
        description="Return the answer as server-sent events rather than one JSON body. "
        "Streaming yields text as it is generated but no citations until the end, since a "
        "citation cannot be resolved before the marker it refers to has been written.",
    )
    include_chunks: bool = Field(
        default=False,
        description="Include the retrieved passages. Off by default because they are "
        "large; on for a UI that shows the evidence beside the answer.",
    )
    include_trace: bool = Field(
        default=False,
        description="Include every step an agentic run took. Empty for the linear "
        "pipeline, which records its single prompt instead.",
    )

    @property
    def is_empty_question(self) -> bool:
        """Whether the question is whitespace only, which ``min_length`` allows."""
        return not self.question.strip()


class CitationResponse(BaseModel):
    """One inline citation, resolved to the passage it points at."""

    marker: int = Field(description="The number as it appears in the answer text, 1-based.")
    chunk_id: str
    document_checksum: str
    page_number: int
    section: str
    text: str = Field(
        description="The cited passage, so a claim can be checked without a second request."
    )

    @classmethod
    def from_domain(cls, citation: Citation) -> CitationResponse:
        """Build from a :class:`~core.generation.answer.Citation`."""
        return cls(
            marker=citation.marker,
            chunk_id=citation.chunk.id,
            document_checksum=citation.document_checksum,
            page_number=citation.page_number,
            section=citation.chunk.section.value,
            text=citation.chunk.text,
        )


class RetrievedChunkResponse(BaseModel):
    """A passage retrieval returned, with the score that ranked it."""

    chunk_id: str
    document_checksum: str
    page_number: int
    section: str
    text: str
    score: float

    @classmethod
    def from_domain(cls, result: SearchResult) -> RetrievedChunkResponse:
        """Build from a :class:`~core.retrieval.vector_store.base.SearchResult`."""
        return cls(
            chunk_id=result.chunk.id,
            document_checksum=result.chunk.document_checksum,
            page_number=result.chunk.page_number,
            section=result.chunk.section.value,
            text=result.chunk.text,
            score=result.score,
        )


class TraceEventResponse(BaseModel):
    """One step of a multi-turn run."""

    agent: str
    step: str
    detail: dict[str, str]

    @classmethod
    def from_domain(cls, event: TraceEvent) -> TraceEventResponse:
        """Build from a :class:`~core.trace.TraceEvent`."""
        return cls(agent=event.agent, step=event.step, detail=dict(event.detail))


class QueryResponse(BaseModel):
    """The answer, its citations, and the evidence behind it."""

    question: str
    answer: str
    citations: list[CitationResponse]
    grounded: bool = Field(
        description="Whether the answer cited anything at all. A cheap, deterministic "
        "precondition rather than a quality score -- an uncited answer cannot be "
        "grounded whatever a judge would say."
    )
    pipeline: str = Field(description="Which strategy answered: linear or agentic.")
    metadata: dict[str, str] = Field(
        description="Provenance of the run -- provider, model, prompt version, and for an "
        "agentic run its plan and whether it completed."
    )
    retrieved_chunks: list[RetrievedChunkResponse] = Field(
        default_factory=list, description="Present when include_chunks was set."
    )
    prompt_chunks: list[RetrievedChunkResponse] = Field(
        default_factory=list,
        description="The passages that actually reached the prompt, in prompt order. "
        "Present when include_chunks was set.",
    )
    trace: list[TraceEventResponse] = Field(
        default_factory=list, description="Present when include_trace was set."
    )

    @classmethod
    def from_domain(
        cls,
        answer: Answer,
        *,
        pipeline: str,
        include_chunks: bool = False,
        include_trace: bool = False,
    ) -> QueryResponse:
        """Build from an :class:`~core.generation.answer.Answer`."""
        return cls(
            question=answer.question,
            answer=answer.text,
            citations=[CitationResponse.from_domain(c) for c in answer.citations],
            grounded=answer.is_grounded,
            pipeline=pipeline,
            metadata=dict(answer.metadata),
            retrieved_chunks=(
                [RetrievedChunkResponse.from_domain(r) for r in answer.retrieved_chunks]
                if include_chunks
                else []
            ),
            prompt_chunks=(
                [RetrievedChunkResponse.from_domain(r) for r in answer.reranked_chunks]
                if include_chunks
                else []
            ),
            trace=(
                [TraceEventResponse.from_domain(e) for e in answer.trace] if include_trace else []
            ),
        )
