"""Unit tests for the supervisor.

The supervisor's whole contract is that its output is one of three values and
nothing else, so most of what is worth testing is the boundary: that an
out-of-range answer cannot get through, and that the classification the model
gave is the one reported.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from core.agents.supervisor import (
    SUPERVISOR_PROMPT_ID,
    Intent,
    IntentDecision,
    Supervisor,
)
from core.generation.prompts import Prompt, load_prompt
from tests.unit.agents.stubs import ScriptedProvider

QUESTION = "Compare the two papers' evaluation setups."

PROMPT = Prompt(
    id="supervisor",
    version=2,
    description="Test routing prompt.",
    system="Classify the request.",
    template="Request:\n\n{question}",
)


def build_supervisor(provider: ScriptedProvider) -> Supervisor:
    return Supervisor(provider, prompt=PROMPT)


class TestRouting:
    @pytest.mark.parametrize("intent", [Intent.QA, Intent.LITERATURE_REVIEW, Intent.COMPARISON])
    def test_reports_the_capability_the_model_chose(self, intent: Intent) -> None:
        provider = ScriptedProvider(structured_responses=[IntentDecision(intent=intent)])

        routing = build_supervisor(provider).route(QUESTION)

        assert routing.intent is intent

    def test_carries_the_reason(self) -> None:
        decision = IntentDecision(intent=Intent.COMPARISON, reason="Two papers are named.")
        provider = ScriptedProvider(structured_responses=[decision])

        routing = build_supervisor(provider).route(QUESTION)

        assert routing.reason == "Two papers are named."

    def test_the_request_reaches_the_prompt_as_data(self) -> None:
        """The request is the untrusted half; rules stay in the system slot."""
        provider = ScriptedProvider(structured_responses=[IntentDecision(intent=Intent.QA)])

        build_supervisor(provider).route(QUESTION)

        call = provider.structured_calls[0]
        assert QUESTION in call.prompt
        assert call.system == PROMPT.system
        assert PROMPT.system not in call.prompt

    def test_records_the_decision_in_the_trace(self) -> None:
        provider = ScriptedProvider(structured_responses=[IntentDecision(intent=Intent.QA)])

        routing = build_supervisor(provider).route(QUESTION)

        assert routing.trace[0].agent == "supervisor"
        assert routing.trace[0].detail["intent"] == "qa"
        assert routing.trace[0].detail["prompt"] == "supervisor@2"


class TestEnumConstraint:
    def test_a_fourth_outcome_cannot_be_constructed(self) -> None:
        """The classifier has three answers; anything else is a validation error,
        not a value a caller has to defend against."""
        with pytest.raises(ValidationError):
            IntentDecision(intent="summarize_everything")  # type: ignore[arg-type]

    def test_the_values_are_what_appear_in_json(self) -> None:
        assert Intent.LITERATURE_REVIEW == "literature_review"


class TestValidation:
    @pytest.mark.parametrize("question", ["", "   "])
    def test_an_empty_request_is_rejected(self, question: str) -> None:
        with pytest.raises(ValueError, match="empty request"):
            build_supervisor(ScriptedProvider()).route(question)


class TestShippedPrompt:
    def test_renders_what_the_supervisor_supplies(self) -> None:
        rendered = load_prompt(SUPERVISOR_PROMPT_ID).render(question=QUESTION)

        assert QUESTION in rendered

    def test_names_every_capability_the_enum_carries(self) -> None:
        """A capability the prompt never mentions is one the model cannot pick."""
        prompt = load_prompt(SUPERVISOR_PROMPT_ID)

        assert all(intent.value in prompt.system for intent in Intent)
