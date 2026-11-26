"""Unit tests for the ``agentic`` pipeline strategy.

This is the seam ADR-0010's central claim rests on: both strategies behind one
interface, so an experiment switches by name. What these pin is that the seam
holds -- the strategy is registered, it returns the same ``Answer`` shape, and
the two chunk lists carry the meanings the evaluation harness reads them with.
"""

from __future__ import annotations

import pytest

from core.agents.orchestrator import Budget, ResearchOrchestrator
from core.agents.pipeline import AgenticPipeline
from core.agents.synthesis import SynthesisAgent
from core.generation.base import PipelineStrategy
from core.generation.prompts import Prompt
from core.registry import get as get_registered
from tests.unit.agents.stubs import (
    CHECKSUM,
    OTHER_CHECKSUM,
    ScriptedProvider,
    StubRetrievalAgent,
    passages,
)

QUESTION = "What did they measure?"

QA_PROMPT = Prompt(
    id="qa",
    version=1,
    description="Test answering prompt.",
    system="Cite with [1].",
    template="Passages:\n{context}\n\nQuestion: {question}",
)
PLAN_PROMPT = Prompt(
    id="research_plan",
    version=1,
    description="Test planning prompt.",
    system="Decompose the question.",
    template="Question:\n\n{question}",
)


def build_pipeline(
    retrieval: StubRetrievalAgent,
    *,
    completion: str = "They measured accuracy [1].",
    max_passages: int = 5,
) -> AgenticPipeline:
    orchestrator = ResearchOrchestrator(
        retrieval,
        SynthesisAgent(ScriptedProvider(completions=[completion]), prompt=QA_PROMPT),
        ScriptedProvider(),
        plan_prompt=PLAN_PROMPT,
        budget=Budget(max_tasks=1),
        max_passages=max_passages,
    )
    return AgenticPipeline(orchestrator)


class TestTheSeam:
    def test_is_registered_under_its_config_name(self) -> None:
        assert get_registered("pipeline", "agentic") is AgenticPipeline

    def test_implements_the_shared_strategy_interface(self) -> None:
        pipeline = build_pipeline(StubRetrievalAgent(default=passages("evidence")))

        assert isinstance(pipeline, PipelineStrategy)
        assert pipeline.name == "agentic"

    def test_returns_an_answer_with_its_citations_resolved(self) -> None:
        pipeline = build_pipeline(StubRetrievalAgent(default=passages("they report accuracy")))

        answer = pipeline.run(QUESTION)

        assert answer.question == QUESTION
        assert answer.text == "They measured accuracy [1]."
        assert [citation.chunk.text for citation in answer.citations] == ["they report accuracy"]
        assert answer.is_grounded is True


class TestChunkLists:
    def test_retrieved_carries_everything_the_run_found(self) -> None:
        found = passages("p1", "p2", "p3")
        pipeline = build_pipeline(StubRetrievalAgent(default=found), max_passages=2)

        answer = pipeline.run(QUESTION)

        assert len(answer.retrieved_chunks) == 3
        assert len(answer.reranked_chunks) == 2

    def test_reranked_is_what_actually_reached_the_prompt(self) -> None:
        found = passages("first", "second")
        pipeline = build_pipeline(StubRetrievalAgent(default=found), max_passages=1)

        answer = pipeline.run(QUESTION)

        assert answer.reranked_chunks[0].chunk.text == "first"
        assert "first" in answer.final_prompt
        assert "second" not in answer.final_prompt

    def test_a_passage_found_by_two_sub_tasks_is_counted_once(self) -> None:
        shared = passages("shared", checksum=CHECKSUM)
        other = passages("other", checksum=OTHER_CHECKSUM)
        retrieval = StubRetrievalAgent({QUESTION: (*shared, *other, *shared)})
        pipeline = build_pipeline(retrieval)

        answer = pipeline.run(QUESTION)

        assert len(answer.retrieved_chunks) == 2


class TestProvenance:
    def test_metadata_names_the_strategy_and_its_plan(self) -> None:
        pipeline = build_pipeline(StubRetrievalAgent(default=passages("evidence")))

        answer = pipeline.run(QUESTION)

        assert answer.metadata["pipeline"] == "agentic"
        assert answer.metadata["tasks"] == "1"
        assert answer.metadata["partial"] == "false"
        assert answer.metadata["max_tasks"] == "1"

    def test_a_partial_run_says_so(self) -> None:
        """An answer built on half a plan must not read as a whole one."""
        pipeline = build_pipeline(StubRetrievalAgent(fail_on=[QUESTION]))

        answer = pipeline.run(QUESTION)

        assert answer.metadata["partial"] == "true"

    def test_the_trace_travels_on_the_answer(self) -> None:
        """The multi-turn analogue of final_prompt -- without it, Faithfulness
        over an agentic run is not computable."""
        pipeline = build_pipeline(StubRetrievalAgent(default=passages("evidence")))

        answer = pipeline.run(QUESTION)

        assert answer.trace
        assert {event.step for event in answer.trace} >= {"plan", "merge", "synthesize"}


class TestValidation:
    @pytest.mark.parametrize("question", ["", "   "])
    def test_an_empty_question_is_rejected(self, question: str) -> None:
        pipeline = build_pipeline(StubRetrievalAgent())

        with pytest.raises(ValueError, match="empty question"):
            pipeline.run(question)
