"""Scoring a generated answer's Faithfulness and Answer Relevance with an LLM
judge (``PRD.md`` §12: v1 generation metrics, Faithfulness target >= 0.85).

**Both metrics judge the exact context the answer actually saw**, reusing
:func:`~core.generation.citations.render_context` over
:attr:`~core.generation.answer.Answer.reranked_chunks` -- the same passages, in
the same numbered form, that went into the generation prompt. Reconstructing
that view any other way risks scoring an answer against passages it was never
actually shown.

**Faithfulness and Relevance are deliberately two calls, not one.** They ask
unrelated questions -- "is this grounded" versus "does this address what was
asked" -- and an answer can fail either independently: a well-grounded answer
that responds to the wrong question, or an on-topic answer that invents a
detail the passages never stated. Merging them into one judgement would hide
which failure occurred, and the fix for each is different (generation
grounding versus retrieval targeting or prompt phrasing).

**What this module does not do.** ``PRD.md`` §9 also requires judge calls
cached by ``(prompt hash, model id, config hash)`` and stochastic metrics
reported as mean +/- std over >= 3 runs -- both are the responsibility of
whatever harness calls this repeatedly (the not-yet-built Experiment/Evaluation
runner), not of a single scoring call. Building a cache for a caller that does
not exist yet would be speculative; see
:mod:`core.evaluation.metrics`, which drew the same boundary for retrieval
metrics. Temperature 0 needs no code here either --
:data:`~core.llm.base.DEFAULT_TEMPERATURE` is already 0 for every provider;
this module just never overrides it.

**``score_faithfulness`` needs the heavy tier -- confirmed live, not assumed
from ADR-0011's other findings.** Asked to judge whether "BERT has 12
transformer layers." is supported by a passage stating exactly that,
``llama3.2:3b`` (the light tier) answered ``supported=False``. The identical
call on Groq's ``openai/gpt-oss-120b`` (the heavy tier) correctly answered
``True``, and correctly told a real claim apart from a fabricated one in the
same answer (0.5, not 0 or 1) on a second case. Claim extraction plus
verification is a harder judgement than the single-passage relevance grading
ADR-0011 measured the light tier succeeding at, and this is squarely in the
territory ADR-0011 already named unreliable for a 3B model. ``score_relevance``
was not caught the same way in this same check -- its single-grade shape is
closer to what ADR-0011 validated -- but neither has had a systematic sample
run against the light tier, so treat that as encouraging, not proven.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field

from core.generation.answer import Answer
from core.generation.citations import render_context
from core.generation.prompts import load_prompt
from core.llm.base import LLMProvider

__all__ = [
    "FAITHFULNESS_PROMPT_ID",
    "MAX_GRADE",
    "RELEVANCE_PROMPT_ID",
    "Claim",
    "ClaimJudgement",
    "FaithfulnessJudgement",
    "FaithfulnessScore",
    "RelevanceJudgement",
    "RelevanceScore",
    "score_faithfulness",
    "score_relevance",
]

FAITHFULNESS_PROMPT_ID = "judge_faithfulness"
RELEVANCE_PROMPT_ID = "judge_relevance"

MAX_GRADE = 2
"""Relevance runs 0-2, matching :data:`core.evaluation.benchmark.MAX_GRADE`'s
reasoning independently rather than importing it: a judge cannot reliably tell
a 4 from a 5, and the two scales exist for the same reason without one being a
special case of the other -- passage relevance and answer relevance are
different judgements that happen to want the same granularity."""


class ClaimJudgement(BaseModel):
    """One extracted claim and whether the passages support it."""

    claim: str = Field(description="One atomic factual claim the answer makes.")
    supported: bool = Field(
        description="True only if the passages state or clearly imply this claim."
    )


class FaithfulnessJudgement(BaseModel):
    """Every claim the answer makes, empty for a refusal or purely procedural answer."""

    claims: list[ClaimJudgement] = Field(default_factory=list)


class RelevanceJudgement(BaseModel):
    """How directly the answer addresses the question, 0-2."""

    grade: int = Field(ge=0, le=MAX_GRADE, description="0, 1 or 2.")


@dataclass(frozen=True, slots=True)
class Claim:
    """One claim the answer made, and whether the judge found it grounded."""

    text: str
    supported: bool


@dataclass(frozen=True, slots=True)
class FaithfulnessScore:
    """Faithfulness for one answer: the fraction of its claims that were supported."""

    score: float
    """0.0-1.0. **1.0 for an answer with no claims** -- a refusal or a purely
    procedural sentence asserts nothing, so there is nothing to be unfaithful
    to. Scoring it 0.0 would penalise exactly the deterministic refusal
    behaviour ``prompts/qa.yaml`` is designed to produce when the passages do
    not answer the question."""

    claims: tuple[Claim, ...]
    """Every claim the judge extracted, so a low score can be read rather than
    only reported -- which claim failed is the actionable fact, not the ratio
    alone."""


@dataclass(frozen=True, slots=True)
class RelevanceScore:
    """Answer Relevance for one answer: how directly it addresses the question."""

    score: float
    """``grade / MAX_GRADE``, 0.0-1.0 -- kept on the same scale as
    :class:`FaithfulnessScore` and :mod:`core.evaluation.metrics`'s retrieval
    scores so the four ``PRD.md`` §12 numbers are directly comparable."""

    grade: int
    """The judge's raw 0-2 grade, for a reader who wants the discrete judgement
    rather than the normalised score."""


def score_faithfulness(answer: Answer, judge: LLMProvider) -> FaithfulnessScore:
    """Score whether ``answer`` is grounded in the passages it was shown.

    Args:
        answer: The generated answer to score.
        judge: The model that decides this. Pass the **heavy tier**
            (:func:`~core.services.build_heavy_provider`) -- confirmed live,
            not assumed: the light tier misjudged a claim directly quoted from
            its own passage as unsupported, and correctly telling a real claim
            from a fabricated one is exactly what this metric exists to do.
            See the module docstring. Temperature is whatever ``judge`` is
            configured with -- every provider defaults to 0
            (:data:`~core.llm.base.DEFAULT_TEMPERATURE`), and ``PRD.md`` §9
            requires it stay there for a reproducible metric.

    Returns:
        The score and the claims it was computed from.
    """
    prompt = load_prompt(FAITHFULNESS_PROMPT_ID)
    judgement = judge.structured(
        prompt.render(context=render_context(answer.reranked_chunks), answer=answer.text),
        FaithfulnessJudgement,
        system=prompt.system,
    )
    claims = tuple(Claim(text=c.claim, supported=c.supported) for c in judgement.claims)
    if not claims:
        return FaithfulnessScore(score=1.0, claims=())
    return FaithfulnessScore(
        score=sum(claim.supported for claim in claims) / len(claims),
        claims=claims,
    )


def score_relevance(answer: Answer, judge: LLMProvider) -> RelevanceScore:
    """Score how directly ``answer`` addresses ``answer.question``.

    Args:
        answer: The generated answer to score.
        judge: The model that decides this. See :func:`score_faithfulness` on
            temperature.

    Returns:
        The grade and its 0.0-1.0 normalisation.
    """
    prompt = load_prompt(RELEVANCE_PROMPT_ID)
    judgement = judge.structured(
        prompt.render(question=answer.question, answer=answer.text),
        RelevanceJudgement,
        system=prompt.system,
    )
    return RelevanceScore(score=judgement.grade / MAX_GRADE, grade=judgement.grade)
