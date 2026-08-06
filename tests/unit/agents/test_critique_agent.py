"""Unit tests for the critique agent.

The two checks are tested separately because they fail differently: the invented-
marker check is arithmetic and must hold whatever the model says, while the claim
review is the model's judgement and must be reported as given. The case that
matters most is their conjunction -- a reviewer approving an answer that cites a
passage nobody supplied must not make that answer supported.
"""

from __future__ import annotations

import pytest

from core.agents.critique import (
    CRITIQUE_PROMPT_ID,
    NO_PASSAGES_ISSUE,
    UNCITED_ISSUE,
    ClaimReview,
    CritiqueAgent,
)
from core.generation.prompts import Prompt, load_prompt
from tests.unit.agents.stubs import ScriptedProvider, passages

QUESTION = "What optimizer was used?"
ANSWER = "They trained with Adam [1]."

PROMPT = Prompt(
    id="critique",
    version=1,
    description="Test critique prompt.",
    system="Review the answer.",
    template="Passages:\n{context}\n\nQuestion: {question}\n\nAnswer:\n{answer}",
)

APPROVED = ClaimReview(supported=True)


def build_agent(provider: ScriptedProvider) -> CritiqueAgent:
    return CritiqueAgent(provider, prompt=PROMPT)


class TestClaimReview:
    def test_reports_the_reviewers_verdict(self) -> None:
        provider = ScriptedProvider(structured_responses=[APPROVED])

        critique = build_agent(provider).run(QUESTION, ANSWER, passages("Adam, lr 1e-4."))

        assert critique.supported is True
        assert critique.unsupported_claims == ()

    def test_surfaces_the_claims_it_could_not_tie_to_a_passage(self) -> None:
        review = ClaimReview(
            supported=False, unsupported_claims=["It outperformed every baseline."]
        )
        provider = ScriptedProvider(structured_responses=[review])

        critique = build_agent(provider).run(QUESTION, ANSWER, passages("Adam, lr 1e-4."))

        assert critique.supported is False
        assert critique.unsupported_claims == ("It outperformed every baseline.",)

    def test_drops_blank_claims_rather_than_reporting_empty_findings(self) -> None:
        review = ClaimReview(supported=False, unsupported_claims=["  ", "A real one."])
        provider = ScriptedProvider(structured_responses=[review])

        critique = build_agent(provider).run(QUESTION, ANSWER, passages("Adam."))

        assert critique.unsupported_claims == ("A real one.",)

    def test_the_answer_and_passages_reach_the_prompt(self) -> None:
        provider = ScriptedProvider(structured_responses=[APPROVED])

        build_agent(provider).run(QUESTION, ANSWER, passages("Adam, lr 1e-4."))

        call = provider.structured_calls[0]
        assert ANSWER in call.prompt
        assert "Adam, lr 1e-4." in call.prompt
        assert call.system == PROMPT.system


class TestInventedCitations:
    def test_are_caught_arithmetically_even_when_the_reviewer_approves(self) -> None:
        """A critic that launders invented references is worse than none."""
        provider = ScriptedProvider(structured_responses=[APPROVED])

        critique = build_agent(provider).run(
            QUESTION, "Adam [1], and also SGD [9].", passages("Adam, lr 1e-4.")
        )

        assert critique.invented_markers == (9,)
        assert critique.supported is False

    def test_real_markers_are_not_flagged(self) -> None:
        provider = ScriptedProvider(structured_responses=[APPROVED])

        critique = build_agent(provider).run(
            QUESTION, "Adam [1][2].", passages("Adam.", "lr 1e-4.")
        )

        assert critique.invented_markers == ()
        assert critique.supported is True


class TestShortCircuits:
    def test_an_answer_written_from_no_passages_is_unsupported(self) -> None:
        provider = ScriptedProvider()

        critique = build_agent(provider).run(QUESTION, ANSWER, ())

        assert critique.supported is False
        assert critique.unsupported_claims == (NO_PASSAGES_ISSUE,)
        assert provider.structured_calls == []

    def test_an_uncited_answer_is_unsupported_without_a_model_call(self) -> None:
        """It cannot be grounded whatever a judge would say -- Answer.is_grounded."""
        provider = ScriptedProvider()

        critique = build_agent(provider).run(QUESTION, "They used Adam.", passages("Adam."))

        assert critique.supported is False
        assert critique.unsupported_claims == (UNCITED_ISSUE,)
        assert provider.structured_calls == []

    def test_an_answer_citing_only_invented_passages_counts_as_uncited(self) -> None:
        provider = ScriptedProvider()

        critique = build_agent(provider).run(QUESTION, "As shown [9].", passages("Adam."))

        assert critique.supported is False
        assert critique.invented_markers == (9,)
        assert provider.structured_calls == []

    def test_the_short_circuit_says_so_in_the_trace(self) -> None:
        critique = build_agent(ScriptedProvider()).run(QUESTION, ANSWER, ())

        assert critique.trace[0].detail["model_call"] == "false"


class TestTrace:
    def test_records_the_verdict_and_prompt_identity(self) -> None:
        provider = ScriptedProvider(structured_responses=[APPROVED])

        critique = build_agent(provider).run(QUESTION, ANSWER, passages("Adam."))

        assert critique.trace[0].agent == "critique"
        assert critique.trace[0].step == "review"
        assert critique.trace[0].detail["supported"] == "true"
        assert critique.trace[0].detail["prompt"] == "critique@1"


class TestValidation:
    @pytest.mark.parametrize("question", ["", "   "])
    def test_an_empty_question_is_rejected(self, question: str) -> None:
        with pytest.raises(ValueError, match="empty question"):
            build_agent(ScriptedProvider()).run(question, ANSWER, passages("Adam."))

    @pytest.mark.parametrize("text", ["", "   "])
    def test_an_empty_answer_is_rejected(self, text: str) -> None:
        with pytest.raises(ValueError, match="empty answer"):
            build_agent(ScriptedProvider()).run(QUESTION, text, passages("Adam."))


class TestShippedPrompt:
    def test_renders_what_the_agent_supplies(self) -> None:
        prompt = load_prompt(CRITIQUE_PROMPT_ID)

        rendered = prompt.render(context="[1] passage", question=QUESTION, answer=ANSWER)

        assert "[1] passage" in rendered
        assert ANSWER in rendered
