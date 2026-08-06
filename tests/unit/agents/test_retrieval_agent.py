"""Unit tests for the self-correcting retrieval agent.

Every dependency is a stub, so these assert on the *control flow* the agent owns
-- when it searches again, what it searches with, and what it costs -- rather
than on retrieval or grading quality, which have their own suites and, for the
grader, need a real model.

What is easy to get silently wrong here, and is therefore what these pin: that a
good first attempt costs exactly one model call, that a rewrite actually reaches
the retriever, that the loop is bounded, that an empty shortlist is not sent to
the grader, and that the reranker ranks against the question the user asked
rather than the query the model invented.
"""

from __future__ import annotations

import pytest

from core.agents.retrieval import (
    GRADE_PROMPT_ID,
    NO_PASSAGES_REASON,
    REWRITE_PROMPT_ID,
    PassageGrade,
    RetrievalAgent,
    RewrittenQuery,
)
from core.generation.prompts import Prompt, load_prompt
from core.parser.document import SectionKind
from tests.unit.agents.stubs import (
    CHECKSUM,
    RecordingReranker,
    ScriptedProvider,
    StubRetriever,
    passages,
)

TASK = "How is catastrophic forgetting mitigated?"
REWRITTEN = "stability plasticity dilemma continual learning"

GRADE_PROMPT = Prompt(
    id="retrieval_grade",
    version=1,
    description="Test grading prompt.",
    system="Grade the passages.",
    template="Passages:\n{context}\n\nQuestion: {question}",
)
REWRITE_PROMPT = Prompt(
    id="query_rewrite",
    version=1,
    description="Test rewrite prompt.",
    system="Rewrite the query.",
    template="Need: {question}\nTried:\n{previous_queries}\nWhy: {reason}",
)

SUFFICIENT = PassageGrade(sufficient=True, reason="The passages state the method.")
INSUFFICIENT = PassageGrade(sufficient=False, reason="No passage names a mitigation.")


def build_agent(
    retriever: StubRetriever,
    provider: ScriptedProvider,
    *,
    reranker: RecordingReranker | None = None,
    top_n: int = 2,
    candidate_k: int = 10,
    max_attempts: int = 2,
) -> RetrievalAgent:
    return RetrievalAgent(
        retriever,
        provider,
        reranker=reranker,
        grade_prompt=GRADE_PROMPT,
        rewrite_prompt=REWRITE_PROMPT,
        top_n=top_n,
        candidate_k=candidate_k,
        max_attempts=max_attempts,
    )


class TestFirstAttemptSucceeds:
    def test_stops_after_one_search(self) -> None:
        retriever = StubRetriever(passages("regularization prevents drift"))
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        finding = build_agent(retriever, provider).run(TASK)

        assert finding.sufficient is True
        assert finding.queries == (TASK,)
        assert len(retriever.calls) == 1

    def test_costs_exactly_one_model_call(self) -> None:
        """The grade. A rewrite the agent never needed is pure budget spend."""
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        build_agent(StubRetriever(passages("a")), provider).run(TASK)

        assert [call.schema for call in provider.structured_calls] == [PassageGrade]

    def test_carries_the_passages_it_found(self) -> None:
        found = passages("first", "second")
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        finding = build_agent(StubRetriever(found), provider).run(TASK)

        assert finding.passages == found
        assert finding.task == TASK


class TestSelfCorrection:
    def test_searches_again_with_the_rewritten_query(self) -> None:
        retriever = StubRetriever(
            passages("unrelated"),
            by_query={REWRITTEN: passages("elastic weight consolidation")},
        )
        provider = ScriptedProvider(
            structured_responses=[INSUFFICIENT, RewrittenQuery(query=REWRITTEN), SUFFICIENT]
        )

        finding = build_agent(retriever, provider).run(TASK)

        assert [call.query for call in retriever.calls] == [TASK, REWRITTEN]
        assert finding.queries == (TASK, REWRITTEN)
        assert finding.sufficient is True
        assert finding.passages[0].chunk.text == "elastic weight consolidation"

    def test_the_rewrite_prompt_sees_what_was_already_tried(self) -> None:
        """Without the history the model has no way to avoid repeating itself."""
        provider = ScriptedProvider(
            structured_responses=[INSUFFICIENT, RewrittenQuery(query=REWRITTEN), SUFFICIENT]
        )

        build_agent(StubRetriever(passages("unrelated")), provider).run(TASK)

        rewrite_prompt = provider.structured_calls[1].prompt
        assert TASK in rewrite_prompt
        assert INSUFFICIENT.reason in rewrite_prompt

    def test_a_blank_rewrite_falls_back_to_the_previous_query(self) -> None:
        """An empty query would make the retriever raise, failing the whole run."""
        retriever = StubRetriever(passages("unrelated"))
        provider = ScriptedProvider(
            structured_responses=[INSUFFICIENT, RewrittenQuery(query="   "), INSUFFICIENT]
        )

        finding = build_agent(retriever, provider).run(TASK)

        assert [call.query for call in retriever.calls] == [TASK, TASK]
        assert finding.sufficient is False


class TestBounds:
    def test_stops_at_max_attempts_even_while_still_insufficient(self) -> None:
        retriever = StubRetriever(passages("unrelated"))
        provider = ScriptedProvider(
            structured_responses=[INSUFFICIENT, RewrittenQuery(query=REWRITTEN), INSUFFICIENT]
        )

        finding = build_agent(retriever, provider, max_attempts=2).run(TASK)

        assert len(retriever.calls) == 2
        assert finding.sufficient is False
        assert provider.structured_calls[-1].schema is PassageGrade

    def test_max_attempts_of_one_disables_the_loop(self) -> None:
        provider = ScriptedProvider(structured_responses=[INSUFFICIENT])

        finding = build_agent(StubRetriever(passages("unrelated")), provider, max_attempts=1).run(
            TASK
        )

        assert finding.queries == (TASK,)
        assert [call.schema for call in provider.structured_calls] == [PassageGrade]

    def test_a_deeper_loop_survives_langgraphs_recursion_limit(self) -> None:
        """Four nodes an attempt outruns LangGraph's default 25 super-steps."""
        retriever = StubRetriever(passages("unrelated"))
        script: list[PassageGrade | RewrittenQuery] = []
        for _ in range(7):
            script += [INSUFFICIENT, RewrittenQuery(query=REWRITTEN)]
        script.append(INSUFFICIENT)
        provider = ScriptedProvider(structured_responses=script)

        finding = build_agent(retriever, provider, max_attempts=8).run(TASK)

        assert len(finding.queries) == 8

    @pytest.mark.parametrize("task", ["", "   "])
    def test_an_empty_task_is_rejected(self, task: str) -> None:
        agent = build_agent(StubRetriever(), ScriptedProvider())

        with pytest.raises(ValueError, match="empty task"):
            agent.run(task)


class TestEmptyRetrieval:
    def test_is_graded_without_a_model_call(self) -> None:
        provider = ScriptedProvider(structured_responses=[])

        finding = build_agent(StubRetriever(()), provider, max_attempts=1).run(TASK)

        assert provider.structured_calls == []
        assert finding.sufficient is False
        assert finding.passages == ()

    def test_still_triggers_a_rewrite(self) -> None:
        """Finding nothing is the clearest case for trying different words."""
        retriever = StubRetriever((), by_query={REWRITTEN: passages("found at last")})
        provider = ScriptedProvider(
            structured_responses=[RewrittenQuery(query=REWRITTEN), SUFFICIENT]
        )

        finding = build_agent(retriever, provider).run(TASK)

        assert finding.sufficient is True
        assert finding.passages[0].chunk.text == "found at last"

    def test_records_why_in_the_trace(self) -> None:
        finding = build_agent(StubRetriever(()), ScriptedProvider(), max_attempts=1).run(TASK)

        grades = [event for event in finding.trace if event.step == "grade"]
        assert grades[0].detail["reason"] == NO_PASSAGES_REASON


class TestRetrievalDepth:
    def test_retrieves_deep_when_a_reranker_will_cut_the_candidates(self) -> None:
        retriever = StubRetriever(passages("a", "b", "c"))
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        build_agent(retriever, provider, reranker=RecordingReranker(), top_n=2, candidate_k=10).run(
            TASK
        )

        assert retriever.calls[0].k == 10

    def test_retrieves_shallow_without_one(self) -> None:
        """Both paths put top_n passages downstream, so a reranking experiment
        measures ranking rather than context length."""
        retriever = StubRetriever(passages("a", "b", "c"))
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        build_agent(retriever, provider, top_n=2, candidate_k=10).run(TASK)

        assert retriever.calls[0].k == 2

    def test_ranks_against_the_task_not_the_rewritten_query(self) -> None:
        reranker = RecordingReranker()
        retriever = StubRetriever(passages("a", "b"))
        provider = ScriptedProvider(
            structured_responses=[INSUFFICIENT, RewrittenQuery(query=REWRITTEN), SUFFICIENT]
        )

        build_agent(retriever, provider, reranker=reranker).run(TASK)

        assert reranker.queries == [TASK, TASK]

    def test_the_reranked_order_is_what_the_finding_carries(self) -> None:
        found = passages("first", "second")
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        finding = build_agent(StubRetriever(found), provider, reranker=RecordingReranker()).run(
            TASK
        )

        assert [result.chunk.text for result in finding.passages] == ["second", "first"]


class TestFilters:
    def test_are_forwarded_to_every_attempt(self) -> None:
        retriever = StubRetriever(passages("unrelated"))
        provider = ScriptedProvider(
            structured_responses=[INSUFFICIENT, RewrittenQuery(query=REWRITTEN), INSUFFICIENT]
        )

        build_agent(retriever, provider).run(
            TASK,
            document_checksums=[CHECKSUM],
            sections=[SectionKind.METHODOLOGY],
        )

        assert all(call.document_checksums == (CHECKSUM,) for call in retriever.calls)
        assert all(call.sections == (SectionKind.METHODOLOGY,) for call in retriever.calls)

    def test_empty_filters_are_normalized_to_no_filter(self) -> None:
        retriever = StubRetriever(passages("a"))
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        build_agent(retriever, provider).run(TASK, document_checksums=[], sections=[])

        assert retriever.calls[0].document_checksums is None
        assert retriever.calls[0].sections is None


class TestTrace:
    def test_records_each_step_in_order(self) -> None:
        retriever = StubRetriever(passages("unrelated"))
        provider = ScriptedProvider(
            structured_responses=[INSUFFICIENT, RewrittenQuery(query=REWRITTEN), SUFFICIENT]
        )

        finding = build_agent(retriever, provider, reranker=RecordingReranker()).run(TASK)

        assert [event.step for event in finding.trace] == [
            "retrieve",
            "rerank",
            "grade",
            "rewrite",
            "retrieve",
            "rerank",
            "grade",
        ]
        assert {event.agent for event in finding.trace} == {"retrieval"}

    def test_carries_the_queries_and_verdicts(self) -> None:
        provider = ScriptedProvider(structured_responses=[SUFFICIENT])

        finding = build_agent(StubRetriever(passages("a")), provider).run(TASK)

        detail = {event.step: event.detail for event in finding.trace}
        assert detail["retrieve"]["query"] == TASK
        assert detail["retrieve"]["hits"] == "1"
        assert detail["grade"]["sufficient"] == "true"


class TestConfiguration:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"top_n": 0}, "top_n must be at least 1"),
            ({"candidate_k": 0}, "candidate_k must be at least 1"),
            ({"max_attempts": 0}, "max_attempts must be at least 1"),
        ],
    )
    def test_rejects_impossible_settings(self, kwargs: dict[str, int], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            build_agent(StubRetriever(), ScriptedProvider(), **kwargs)  # type: ignore[arg-type]

    def test_rejects_reranking_fewer_candidates_than_wanted(self) -> None:
        with pytest.raises(ValueError, match="must be at least top_n"):
            build_agent(
                StubRetriever(),
                ScriptedProvider(),
                reranker=RecordingReranker(),
                top_n=5,
                candidate_k=3,
            )

    def test_without_a_reranker_candidate_k_is_allowed_to_be_small(self) -> None:
        """It is unused on that path, so rejecting it would refuse a valid config."""
        build_agent(StubRetriever(), ScriptedProvider(), top_n=5, candidate_k=1)


class TestShippedPrompts:
    """The agent's defaults are files on disk; a typo there is a runtime failure."""

    def test_the_grade_prompt_renders_what_the_agent_supplies(self) -> None:
        prompt = load_prompt(GRADE_PROMPT_ID)

        rendered = prompt.render(context="[1] passage", question=TASK)

        assert "[1] passage" in rendered
        assert TASK in rendered

    def test_the_rewrite_prompt_renders_what_the_agent_supplies(self) -> None:
        prompt = load_prompt(REWRITE_PROMPT_ID)

        rendered = prompt.render(question=TASK, previous_queries="- one", reason="nothing found")

        assert "- one" in rendered
        assert "nothing found" in rendered
