"""Unit tests for the research orchestrator.

The retrieval agent is stubbed and the synthesis and critique agents are real,
run against a scripted provider: what the orchestrator owns is planning,
fan-out, merging, budget and failure handling, and the parts of that chain most
easily broken without a test noticing are the merge order (a first sub-task that
fills the prompt makes decomposition harmful) and the failure path (one branch
raising must not lose the others' work).
"""

from __future__ import annotations

import time

import pytest

from core.agents import orchestrator
from core.agents.critique import ClaimReview, CritiqueAgent
from core.agents.orchestrator import (
    PLAN_PROMPT_ID,
    Budget,
    ResearchOrchestrator,
    ResearchPlan,
    merge_passages,
)
from core.agents.state import Finding
from core.agents.synthesis import SynthesisAgent
from core.generation.linear import NO_CONTEXT_ANSWER
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMUnavailableError
from tests.unit.agents.stubs import (
    CHECKSUM,
    OTHER_CHECKSUM,
    ScriptedProvider,
    StubRetrievalAgent,
    passages,
)

QUESTION = "How do the two methods handle forgetting, and what do they cost?"
TASK_A = "How does each method handle forgetting?"
TASK_B = "What does each method cost?"

PLAN_PROMPT = Prompt(
    id="research_plan",
    version=1,
    description="Test planning prompt.",
    system="Decompose the question.",
    template="Question:\n\n{question}",
)
QA_PROMPT = Prompt(
    id="qa",
    version=1,
    description="Test answering prompt.",
    system="Cite with [1].",
    template="Passages:\n{context}\n\nQuestion: {question}",
)
CRITIQUE_PROMPT = Prompt(
    id="critique",
    version=1,
    description="Test critique prompt.",
    system="Review the answer.",
    template="Passages:\n{context}\n\nQuestion: {question}\n\nAnswer:\n{answer}",
)

TWO_TASKS = ResearchPlan(tasks=[TASK_A, TASK_B])


def build_orchestrator(
    retrieval: StubRetrievalAgent,
    *,
    planner: ScriptedProvider | None = None,
    writer: ScriptedProvider | None = None,
    critic: ScriptedProvider | None = None,
    budget: Budget | None = None,
    max_passages: int = 5,
) -> ResearchOrchestrator:
    return ResearchOrchestrator(
        retrieval,
        SynthesisAgent(writer or ScriptedProvider(completions=["Answer [1]."]), prompt=QA_PROMPT),
        planner or ScriptedProvider(structured_responses=[TWO_TASKS]),
        critique=(CritiqueAgent(critic, prompt=CRITIQUE_PROMPT) if critic else None),
        plan_prompt=PLAN_PROMPT,
        budget=budget,
        max_passages=max_passages,
    )


class TestPlanning:
    def test_fans_out_one_agent_per_sub_task(self) -> None:
        retrieval = StubRetrievalAgent(default=passages("shared"))

        result = build_orchestrator(retrieval).run(QUESTION)

        assert sorted(retrieval.tasks) == sorted([TASK_A, TASK_B])
        assert result.tasks == (TASK_A, TASK_B)
        assert len(result.findings) == 2

    def test_a_single_task_budget_skips_the_planning_call(self) -> None:
        """The cheapest configuration, and the cleanest ablation of decomposition."""
        planner = ScriptedProvider(structured_responses=[])
        retrieval = StubRetrievalAgent(default=passages("shared"))

        result = build_orchestrator(retrieval, planner=planner, budget=Budget(max_tasks=1)).run(
            QUESTION
        )

        assert planner.structured_calls == []
        assert result.tasks == (QUESTION,)
        assert retrieval.tasks == [QUESTION]

    def test_truncates_a_plan_to_the_budget(self) -> None:
        plan = ResearchPlan(tasks=[TASK_A, TASK_B, "A third", "A fourth"])
        planner = ScriptedProvider(structured_responses=[plan])
        retrieval = StubRetrievalAgent(default=passages("shared"))

        result = build_orchestrator(retrieval, planner=planner, budget=Budget(max_tasks=2)).run(
            QUESTION
        )

        assert result.tasks == (TASK_A, TASK_B)

    def test_drops_blank_and_repeated_sub_tasks(self) -> None:
        """Each one would otherwise cost a full retrieval agent."""
        plan = ResearchPlan(tasks=[TASK_A, "  ", TASK_A, TASK_B])
        planner = ScriptedProvider(structured_responses=[plan])

        result = build_orchestrator(
            StubRetrievalAgent(default=passages("shared")), planner=planner
        ).run(QUESTION)

        assert result.tasks == (TASK_A, TASK_B)

    def test_an_empty_plan_falls_back_to_the_question(self) -> None:
        planner = ScriptedProvider(structured_responses=[ResearchPlan(tasks=[])])
        retrieval = StubRetrievalAgent(default=passages("shared"))

        result = build_orchestrator(retrieval, planner=planner).run(QUESTION)

        assert result.tasks == (QUESTION,)
        assert retrieval.tasks == [QUESTION]


class TestMerging:
    def test_interleaves_the_findings_by_rank(self) -> None:
        """Round-robin, so every sub-question is represented in the prompt."""
        first = Finding(TASK_A, (TASK_A,), passages("a1", "a2", checksum=CHECKSUM), True)
        second = Finding(TASK_B, (TASK_B,), passages("b1", "b2", checksum=OTHER_CHECKSUM), True)

        merged = merge_passages([first, second], 4)

        assert [result.chunk.text for result in merged] == ["a1", "b1", "a2", "b2"]

    def test_stops_at_the_cap(self) -> None:
        first = Finding(TASK_A, (TASK_A,), passages("a1", "a2", checksum=CHECKSUM), True)
        second = Finding(TASK_B, (TASK_B,), passages("b1", "b2", checksum=OTHER_CHECKSUM), True)

        merged = merge_passages([first, second], 3)

        assert [result.chunk.text for result in merged] == ["a1", "b1", "a2"]

    def test_a_chunk_found_twice_appears_once(self) -> None:
        """A duplicate in the prompt would let one passage be cited under two numbers."""
        shared = passages("same", checksum=CHECKSUM)
        first = Finding(TASK_A, (TASK_A,), shared, True)
        second = Finding(TASK_B, (TASK_B,), shared, True)

        merged = merge_passages([first, second], 5)

        assert len(merged) == 1

    def test_no_findings_merge_to_nothing(self) -> None:
        assert merge_passages([], 5) == ()

    def test_the_cap_defaults_to_the_linear_pipelines_width(self) -> None:
        """So a single-task run shows the model exactly as many passages as
        `linear` would, and the comparison is about which passages, not how many."""
        retrieval = StubRetrievalAgent(default=passages("p1", "p2", "p3", "p4", "p5", "p6"))

        result = ResearchOrchestrator(
            retrieval,
            SynthesisAgent(ScriptedProvider(completions=["Answer [1]."]), prompt=QA_PROMPT),
            ScriptedProvider(),
            plan_prompt=PLAN_PROMPT,
            budget=Budget(max_tasks=1),
        ).run(QUESTION)

        assert len(result.passages) == 5


class TestSynthesis:
    def test_answers_the_original_question_not_a_sub_task(self) -> None:
        """The reader asked the question; the merged passages answer that."""
        writer = ScriptedProvider(completions=["Answer [1]."])

        build_orchestrator(StubRetrievalAgent(default=passages("evidence")), writer=writer).run(
            QUESTION
        )

        assert QUESTION in writer.complete_calls[0][0]

    def test_citations_resolve_against_the_merged_list(self) -> None:
        first = passages("first passage", checksum=CHECKSUM)
        second = passages("second passage", checksum=OTHER_CHECKSUM)
        retrieval = StubRetrievalAgent({TASK_A: first, TASK_B: second})
        writer = ScriptedProvider(completions=["Both say so [1][2]."])

        result = build_orchestrator(retrieval, writer=writer).run(QUESTION)

        assert [citation.chunk.text for citation in result.citations] == [
            "first passage",
            "second passage",
        ]

    def test_finding_nothing_declines_like_the_linear_pipeline(self) -> None:
        writer = ScriptedProvider(completions=[])

        result = build_orchestrator(StubRetrievalAgent(), writer=writer).run(QUESTION)

        assert result.text == NO_CONTEXT_ANSWER
        assert writer.complete_calls == []


class TestPartialFailure:
    def test_one_failed_sub_task_does_not_lose_the_others(self) -> None:
        retrieval = StubRetrievalAgent({TASK_B: passages("survivor")}, fail_on=[TASK_A])

        result = build_orchestrator(retrieval).run(QUESTION)

        assert result.partial is True
        assert result.text == "Answer [1]."
        assert [result.chunk.text for result in result.passages] == ["survivor"]

    def test_the_failure_is_reported_as_a_finding(self) -> None:
        retrieval = StubRetrievalAgent(
            {TASK_B: passages("survivor")}, fail_on=[TASK_A], error=RuntimeError("index gone")
        )

        result = build_orchestrator(retrieval).run(QUESTION)

        failed = next(finding for finding in result.findings if finding.error is not None)
        assert failed.task == TASK_A
        assert failed.error is not None
        assert "index gone" in failed.error
        assert failed.passages == ()

    def test_a_complete_run_is_not_partial(self) -> None:
        result = build_orchestrator(StubRetrievalAgent(default=passages("found"))).run(QUESTION)

        assert result.partial is False

    def test_an_unreachable_provider_fails_the_run(self) -> None:
        """Synthesis needs it too, so swallowing this would answer from nothing."""
        retrieval = StubRetrievalAgent(
            fail_on=[TASK_A, TASK_B], error=LLMUnavailableError("ollama is not running")
        )

        with pytest.raises(LLMUnavailableError):
            build_orchestrator(retrieval).run(QUESTION)


class TestCritique:
    def test_is_skipped_entirely_when_no_critic_is_configured(self) -> None:
        """Dropping the critic is the first cut in the triage order, so it has
        to be a configuration change rather than a code change."""
        result = build_orchestrator(StubRetrievalAgent(default=passages("found"))).run(QUESTION)

        assert result.critique is None

    def test_reviews_the_answer_when_one_is(self) -> None:
        critic = ScriptedProvider(structured_responses=[ClaimReview(supported=True)])

        result = build_orchestrator(
            StubRetrievalAgent(default=passages("found")), critic=critic
        ).run(QUESTION)

        assert result.critique is not None
        assert result.critique.supported is True

    def test_an_unsupported_verdict_does_not_suppress_the_answer(self) -> None:
        """The critic reports; it does not repair or withhold."""
        review = ClaimReview(supported=False, unsupported_claims=["Answer [1]."])
        critic = ScriptedProvider(structured_responses=[review])

        result = build_orchestrator(
            StubRetrievalAgent(default=passages("found")), critic=critic
        ).run(QUESTION)

        assert result.text == "Answer [1]."
        assert result.critique is not None
        assert result.critique.supported is False


def expire_after_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every clock reading after the deadline is set fall past it.

    A tiny ``max_wall_seconds`` would not do: ``time.monotonic()`` is coarse
    (~15ms on Windows), so a nanosecond budget reads as not-yet-expired and the
    test silently asserts nothing. Advancing the clock instead makes the
    expiry exact and platform-independent.
    """
    start = time.monotonic()
    readings = iter([start])
    monkeypatch.setattr(orchestrator.time, "monotonic", lambda: next(readings, start + 1e6))


class TestBudget:
    def test_an_expired_deadline_skips_retrieval_but_still_answers(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A run that times out into silence is not a result; a late answer is."""
        expire_after_start(monkeypatch)
        retrieval = StubRetrievalAgent(default=passages("never reached"))
        writer = ScriptedProvider(completions=[])

        result = build_orchestrator(retrieval, writer=writer).run(QUESTION)

        assert retrieval.tasks == []
        assert result.partial is True
        assert result.text == NO_CONTEXT_ANSWER

    def test_an_expired_deadline_skips_the_critique(self, monkeypatch: pytest.MonkeyPatch) -> None:
        expire_after_start(monkeypatch)
        critic = ScriptedProvider(structured_responses=[])

        result = build_orchestrator(
            StubRetrievalAgent(default=passages("found")), critic=critic
        ).run(QUESTION)

        assert result.critique is None
        assert critic.structured_calls == []
        assert any(event.step == "critique_skipped" for event in result.trace)

    def test_a_run_inside_its_budget_is_not_cut_short(self) -> None:
        critic = ScriptedProvider(structured_responses=[ClaimReview(supported=True)])

        result = build_orchestrator(
            StubRetrievalAgent(default=passages("found")), critic=critic
        ).run(QUESTION)

        assert result.partial is False
        assert result.critique is not None

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"max_tasks": 0}, "max_tasks must be at least 1"),
            ({"max_wall_seconds": 0}, "max_wall_seconds must be positive"),
        ],
    )
    def test_rejects_impossible_limits(self, kwargs: dict[str, float], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            Budget(**kwargs)  # type: ignore[arg-type]

    def test_rejects_a_passage_cap_below_one(self) -> None:
        with pytest.raises(ValueError, match="max_passages must be at least 1"):
            build_orchestrator(StubRetrievalAgent(), max_passages=0)


class TestTrace:
    def test_aggregates_the_orchestrators_steps_and_the_agents(self) -> None:
        critic = ScriptedProvider(structured_responses=[ClaimReview(supported=True)])
        retrieval = StubRetrievalAgent(default=passages("found"))

        result = build_orchestrator(retrieval, critic=critic).run(QUESTION)

        steps = [event.step for event in result.trace]
        assert steps[0] == "plan"
        assert "merge" in steps
        assert "synthesize" in steps
        assert "review" in steps

    def test_records_the_plan_it_chose(self) -> None:
        result = build_orchestrator(StubRetrievalAgent(default=passages("found"))).run(QUESTION)

        plan = next(event for event in result.trace if event.step == "plan")
        assert plan.detail["tasks"] == "2"
        assert TASK_A in plan.detail["plan"]


class TestValidation:
    @pytest.mark.parametrize("question", ["", "   "])
    def test_an_empty_question_is_rejected(self, question: str) -> None:
        with pytest.raises(ValueError, match="empty question"):
            build_orchestrator(StubRetrievalAgent()).run(question)


class TestShippedPrompt:
    def test_renders_what_the_planner_supplies(self) -> None:
        rendered = load_prompt(PLAN_PROMPT_ID).render(question=QUESTION)

        assert QUESTION in rendered
