"""Unit tests for Faithfulness and Answer Relevance.

No model runs here -- the judge is scripted, so what these pin is the
arithmetic (score = supported claims / total claims; grade / MAX_GRADE) and the
one behaviour that is easy to get backwards: a refusal that asserts nothing
scores *faithful*, not unfaithful, because there is nothing ungrounded in it.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from core.evaluation.generation import (
    Claim,
    ClaimJudgement,
    FaithfulnessJudgement,
    RelevanceJudgement,
    score_faithfulness,
    score_relevance,
)
from core.generation.answer import Answer
from core.retrieval.vector_store.base import SearchResult
from tests.unit.agents.stubs import CHECKSUM, ScriptedProvider, passages


def answer(
    *,
    question: str = "What is X?",
    text: str = "X is Y.",
    chunks: Sequence[SearchResult] = (),
) -> Answer:
    return Answer(question=question, text=text, reranked_chunks=tuple(chunks))


def faithfulness_judge(*claim_pairs: tuple[str, bool]) -> ScriptedProvider:
    claims = [ClaimJudgement(claim=text, supported=supported) for text, supported in claim_pairs]
    return ScriptedProvider(structured_responses=[FaithfulnessJudgement(claims=claims)])


def relevance_judge(grade: int) -> ScriptedProvider:
    return ScriptedProvider(structured_responses=[RelevanceJudgement(grade=grade)])


class TestFaithfulness:
    def test_every_claim_supported_scores_one(self) -> None:
        judge = faithfulness_judge(("X is Y.", True))

        result = score_faithfulness(answer(), judge)

        assert result.score == 1.0

    def test_no_claim_supported_scores_zero(self) -> None:
        judge = faithfulness_judge(("X is Y.", False))

        result = score_faithfulness(answer(), judge)

        assert result.score == 0.0

    def test_the_score_is_the_fraction_supported(self) -> None:
        judge = faithfulness_judge(("A", True), ("B", False), ("C", True), ("D", False))

        result = score_faithfulness(answer(), judge)

        assert result.score == pytest.approx(0.5)

    def test_a_refusal_with_no_claims_is_perfectly_faithful(self) -> None:
        """Nothing was asserted, so nothing is ungrounded -- scoring this 0.0
        would penalise the exact deterministic-refusal behaviour prompts/qa.yaml
        is designed to produce."""
        judge = faithfulness_judge()

        result = score_faithfulness(
            answer(text="I could not find anything in the indexed papers."), judge
        )

        assert result.score == 1.0
        assert result.claims == ()

    def test_the_claims_are_returned_for_inspection(self) -> None:
        judge = faithfulness_judge(("X is Y.", True), ("X is Z.", False))

        result = score_faithfulness(answer(), judge)

        assert result.claims == (
            Claim(text="X is Y.", supported=True),
            Claim(text="X is Z.", supported=False),
        )

    def test_the_context_shown_to_the_judge_is_what_the_answer_actually_saw(self) -> None:
        judge = faithfulness_judge(("X is Y.", True))
        shown = passages("The passage the generator actually used.", checksum=CHECKSUM)

        score_faithfulness(answer(chunks=shown), judge)

        assert "The passage the generator actually used." in judge.structured_calls[0].prompt

    def test_the_answer_text_reaches_the_judge(self) -> None:
        judge = faithfulness_judge(("X is Y.", True))

        score_faithfulness(answer(text="A very specific answer sentence."), judge)

        assert "A very specific answer sentence." in judge.structured_calls[0].prompt


class TestRelevance:
    @pytest.mark.parametrize("grade,expected", [(0, 0.0), (1, 0.5), (2, 1.0)])
    def test_the_score_is_the_grade_normalised(self, grade: int, expected: float) -> None:
        result = score_relevance(answer(), relevance_judge(grade))

        assert (result.grade, result.score) == (grade, expected)

    def test_the_question_reaches_the_judge(self) -> None:
        judge = relevance_judge(2)

        score_relevance(answer(question="A very specific question?"), judge)

        assert "A very specific question?" in judge.structured_calls[0].prompt

    def test_the_answer_text_reaches_the_judge(self) -> None:
        judge = relevance_judge(2)

        score_relevance(answer(text="A very specific answer sentence."), judge)

        assert "A very specific answer sentence." in judge.structured_calls[0].prompt
