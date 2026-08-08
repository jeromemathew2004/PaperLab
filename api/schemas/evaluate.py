"""Ad-hoc evaluation of a single question/answer pair.

``system_design_document.md`` §7 marks ``POST /v1/evaluate`` "debugging only":
the normal path is ``GET /v1/experiments/{id}/evaluation`` once experiments
exist. This scores exactly one question and persists nothing.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from api.schemas.query import CitationResponse
from core.evaluation.generation import Claim, FaithfulnessScore, RelevanceScore
from core.generation.answer import Answer
from core.parser.document import SectionKind

__all__ = ["ClaimResponse", "EvaluateRequest", "EvaluateResponse"]


class EvaluateRequest(BaseModel):
    """A question to answer and score, outside of any experiment."""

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

    @property
    def is_empty_question(self) -> bool:
        """Whether the question is whitespace only, which ``min_length`` allows."""
        return not self.question.strip()


class ClaimResponse(BaseModel):
    """One claim the answer made, and whether the judge found it grounded."""

    text: str
    supported: bool

    @classmethod
    def from_domain(cls, claim: Claim) -> ClaimResponse:
        """Build from a :class:`~core.evaluation.generation.Claim`."""
        return cls(text=claim.text, supported=claim.supported)


class EvaluateResponse(BaseModel):
    """A cited answer, scored for Faithfulness and Answer Relevance."""

    question: str
    answer: str
    citations: list[CitationResponse]
    faithfulness: float = Field(
        description="0.0-1.0, the fraction of the answer's claims the judge found grounded "
        "in the retrieved passages. See core.evaluation.generation.score_faithfulness."
    )
    faithfulness_claims: list[ClaimResponse] = Field(
        description="Every claim the judge extracted, so a low score can be read rather "
        "than only reported -- which claim failed is the actionable fact."
    )
    relevance: float = Field(
        description="0.0-1.0, how directly the answer addresses the question, independent "
        "of whether it is grounded. See core.evaluation.generation.score_relevance."
    )
    relevance_grade: int = Field(description="The judge's raw 0-2 grade.")

    @classmethod
    def from_domain(
        cls,
        answer: Answer,
        *,
        faithfulness: FaithfulnessScore,
        relevance: RelevanceScore,
    ) -> EvaluateResponse:
        """Build from the domain types ``score_faithfulness``/``score_relevance`` return."""
        return cls(
            question=answer.question,
            answer=answer.text,
            citations=[CitationResponse.from_domain(c) for c in answer.citations],
            faithfulness=faithfulness.score,
            faithfulness_claims=[ClaimResponse.from_domain(c) for c in faithfulness.claims],
            relevance=relevance.score,
            relevance_grade=relevance.grade,
        )
