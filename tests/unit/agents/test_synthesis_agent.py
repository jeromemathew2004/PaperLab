"""Unit tests for the synthesis agent.

The agent is thin by design (it answers with the linear pipeline's own prompt),
so what these pin is the part that is not thin: that citations resolve against
exactly the passages that were rendered, and that an empty passage list declines
identically to the linear path without paying for a model call.
"""

from __future__ import annotations

import pytest

from core.agents.synthesis import SynthesisAgent
from core.generation.linear import NO_CONTEXT_ANSWER
from core.generation.prompts import Prompt
from tests.unit.agents.stubs import ScriptedProvider, passages

QUESTION = "What optimizer was used?"

PROMPT = Prompt(
    id="qa",
    version=3,
    description="Test answering prompt.",
    system="Cite with [1].",
    template="Passages:\n{context}\n\nQuestion: {question}",
)


def build_agent(provider: ScriptedProvider) -> SynthesisAgent:
    return SynthesisAgent(provider, prompt=PROMPT)


class TestAnswering:
    def test_returns_the_models_text(self) -> None:
        provider = ScriptedProvider(completions=["Adam was used [1]."])

        result = build_agent(provider).run(QUESTION, passages("They trained with Adam."))

        assert result.text == "Adam was used [1]."

    def test_citations_resolve_to_the_passages_that_were_rendered(self) -> None:
        found = passages("first passage", "second passage")
        provider = ScriptedProvider(completions=["Both agree [1][2]."])

        result = build_agent(provider).run(QUESTION, found)

        assert [citation.marker for citation in result.citations] == [1, 2]
        assert [citation.chunk.text for citation in result.citations] == [
            "first passage",
            "second passage",
        ]

    def test_an_invented_marker_is_dropped_rather_than_pointed_somewhere(self) -> None:
        provider = ScriptedProvider(completions=["As shown [7]."])

        result = build_agent(provider).run(QUESTION, passages("only passage"))

        assert result.citations == ()

    def test_the_passages_reach_the_prompt_numbered(self) -> None:
        provider = ScriptedProvider(completions=["Answer [1]."])

        result = build_agent(provider).run(QUESTION, passages("alpha", "beta"))

        assert "[1] (page 1, methodology)\nalpha" in result.prompt
        assert "[2] (page 2, methodology)\nbeta" in result.prompt

    def test_the_rules_travel_in_the_system_slot(self) -> None:
        """Passages are untrusted data; instructions must not share their message."""
        provider = ScriptedProvider(completions=["Answer [1]."])

        build_agent(provider).run(QUESTION, passages("alpha"))

        prompt, system = provider.complete_calls[0]
        assert system == PROMPT.system
        assert PROMPT.system not in prompt


class TestNoPassages:
    def test_declines_exactly_as_the_linear_pipeline_does(self) -> None:
        """Two spellings of one refusal would read as a strategy difference."""
        provider = ScriptedProvider()

        result = build_agent(provider).run(QUESTION, ())

        assert result.text == NO_CONTEXT_ANSWER

    def test_costs_no_model_call(self) -> None:
        provider = ScriptedProvider()

        result = build_agent(provider).run(QUESTION, ())

        assert provider.complete_calls == []
        assert result.prompt == ""
        assert result.citations == ()

    def test_says_so_in_the_trace(self) -> None:
        result = build_agent(ScriptedProvider()).run(QUESTION, ())

        assert result.trace[0].detail["model_call"] == "false"


class TestTrace:
    def test_records_the_prompt_identity_and_citation_count(self) -> None:
        provider = ScriptedProvider(completions=["Answer [1]."])

        result = build_agent(provider).run(QUESTION, passages("alpha"))

        assert result.trace[0].agent == "synthesis"
        assert result.trace[0].detail["prompt"] == "qa@3"
        assert result.trace[0].detail["citations"] == "1"


class TestValidation:
    @pytest.mark.parametrize("question", ["", "   "])
    def test_an_empty_question_is_rejected(self, question: str) -> None:
        agent = build_agent(ScriptedProvider())

        with pytest.raises(ValueError, match="empty question"):
            agent.run(question, passages("alpha"))


class TestDefaultPrompt:
    def test_loads_the_shipped_qa_prompt(self) -> None:
        """The same file the linear pipeline uses -- see the module docstring."""
        agent = SynthesisAgent(ScriptedProvider())

        assert agent.prompt.id == "qa"
