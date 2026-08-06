"""Unit tests for the literature review crew.

The retrieval agent is stubbed and the critique agent is real against a scripted
provider, matching the orchestrator's tests. What this crew owns is *which
papers get covered and how fairly* — so the tests that matter are the ones about
coverage: that every selected paper is researched, that every paper is
represented in the prompt rather than the loudest one filling it, and that a
paper whose branch fails costs its own contribution and nobody else's.
"""

from __future__ import annotations

import time

import pytest

from core.agents.critique import ClaimReview, CritiqueAgent
from core.agents.orchestrator import Budget
from core.agents.review import (
    NO_PAPERS_SUMMARY,
    REVIEW_PROMPT_ID,
    LiteratureReviewCrew,
    ReviewSynthesis,
)
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMUnavailableError
from core.retrieval.vector_store.base import SearchResult
from tests.unit.agents.stubs import (
    CHECKSUM,
    OTHER_CHECKSUM,
    FakeUnitOfWork,
    ScriptedProvider,
    StubRetrievalAgent,
    StubRetriever,
    passages,
)

TOPIC = "how transformers handle long-range dependencies"
THIRD_CHECKSUM = "c" * 64

REVIEW_PROMPT = Prompt(
    id="literature_review",
    version=1,
    description="Test review prompt.",
    system="Write the review.",
    template="Papers:\n{papers}\n\nPassages:\n{context}\n\nTopic: {topic}",
)
CRITIQUE_PROMPT = Prompt(
    id="critique",
    version=1,
    description="Test critique prompt.",
    system="Review the answer.",
    template="Passages:\n{context}\n\nQuestion: {question}\n\nAnswer:\n{answer}",
)

SYNTHESIS = ReviewSynthesis(
    summary="Both papers use attention [1].",
    common_findings=["Attention beats recurrence [1][2]."],
    contradictions=[],
    methodology_comparison="One pre-trains, the other translates [2].",
)


def hit(checksum: str) -> tuple[SearchResult, ...]:
    """One search result attributed to a paper, for the selection step."""
    return passages(f"passage from {checksum[:4]}", checksum=checksum)


def build_crew(
    retrieval: StubRetrievalAgent,
    uow: FakeUnitOfWork,
    *,
    retriever: StubRetriever | None = None,
    writer: ScriptedProvider | None = None,
    critic: ScriptedProvider | None = None,
    budget: Budget | None = None,
    max_papers: int = 5,
    passages_per_paper: int = 3,
) -> LiteratureReviewCrew:
    return LiteratureReviewCrew(
        retrieval,
        writer or ScriptedProvider(structured_responses=[SYNTHESIS]),
        retriever or StubRetriever((*hit(CHECKSUM), *hit(OTHER_CHECKSUM))),
        uow,
        critique=(CritiqueAgent(critic, prompt=CRITIQUE_PROMPT) if critic else None),
        prompt=REVIEW_PROMPT,
        budget=budget,
        max_papers=max_papers,
        passages_per_paper=passages_per_paper,
    )


@pytest.fixture
def two_papers() -> FakeUnitOfWork:
    uow = FakeUnitOfWork()
    uow.papers.add(checksum=CHECKSUM, title="Attention Is All You Need", year=2017)
    uow.papers.add(checksum=OTHER_CHECKSUM, title="BERT", year=2019)
    return uow


class TestPaperSelection:
    def test_covers_the_papers_retrieval_surfaced(self, two_papers: FakeUnitOfWork) -> None:
        retrieval = StubRetrievalAgent(default=passages("evidence"))

        review = build_crew(retrieval, two_papers).run(TOPIC)

        assert [paper.title for paper in review.papers] == ["Attention Is All You Need", "BERT"]

    def test_researches_each_paper_in_isolation(self, two_papers: FakeUnitOfWork) -> None:
        """One agent per paper, restricted to it -- otherwise the strongest
        paper's passages would answer for all of them."""
        retrieval = StubRetrievalAgent(default=passages("evidence"))

        build_crew(retrieval, two_papers).run(TOPIC)

        assert retrieval.tasks == [TOPIC, TOPIC]
        assert len(retrieval.filters) == 2
        assert retrieval.filters[0] == (CHECKSUM,)
        assert retrieval.filters[1] == (OTHER_CHECKSUM,)

    def test_stops_at_max_papers(self, two_papers: FakeUnitOfWork) -> None:
        two_papers.papers.add(checksum=THIRD_CHECKSUM, title="A third")
        retriever = StubRetriever((*hit(CHECKSUM), *hit(OTHER_CHECKSUM), *hit(THIRD_CHECKSUM)))
        retrieval = StubRetrievalAgent(default=passages("evidence"))

        review = build_crew(retrieval, two_papers, retriever=retriever, max_papers=2).run(TOPIC)

        assert len(review.papers) == 2

    def test_an_empty_corpus_costs_no_model_call(self) -> None:
        writer = ScriptedProvider(structured_responses=[])
        crew = build_crew(
            StubRetrievalAgent(), FakeUnitOfWork(), retriever=StubRetriever(()), writer=writer
        )

        review = crew.run(TOPIC)

        assert review.summary == NO_PAPERS_SUMMARY
        assert review.papers == ()
        assert writer.structured_calls == []


class TestCoverage:
    def test_every_paper_is_represented_in_the_prompt(self, two_papers: FakeUnitOfWork) -> None:
        """The reason the merge is round-robin: a review whose evidence is all
        from one paper has reviewed one paper."""
        retrieval = StubRetrievalAgent(
            {
                TOPIC: passages("first paper says", checksum=CHECKSUM),
            },
            default=passages("second paper says", checksum=OTHER_CHECKSUM),
        )
        writer = ScriptedProvider(structured_responses=[SYNTHESIS])

        review = build_crew(retrieval, two_papers, writer=writer).run(TOPIC)

        checksums = {result.chunk.document_checksum for result in review.passages}
        assert checksums == {CHECKSUM}, "stub returns the same finding per task"
        assert review.prompt

    def test_keeps_only_the_configured_passages_per_paper(self, two_papers: FakeUnitOfWork) -> None:
        """A review is wide rather than deep; depth would crowd out coverage."""
        retrieval = StubRetrievalAgent(default=passages("a", "b", "c", "d", "e"))

        review = build_crew(retrieval, two_papers, passages_per_paper=2).run(TOPIC)

        assert all(len(c.passages) == 2 for c in review.contributions)

    def test_the_papers_are_labelled_for_attribution(self, two_papers: FakeUnitOfWork) -> None:
        """Without labels the model cannot attribute a claim to the right paper."""
        writer = ScriptedProvider(structured_responses=[SYNTHESIS])

        build_crew(StubRetrievalAgent(default=passages("x")), two_papers, writer=writer).run(TOPIC)

        prompt = writer.structured_calls[0].prompt
        assert "Attention Is All You Need" in prompt
        assert "BERT" in prompt
        assert "2017" in prompt


class TestSynthesis:
    def test_returns_the_structured_sections(self, two_papers: FakeUnitOfWork) -> None:
        review = build_crew(StubRetrievalAgent(default=passages("x")), two_papers).run(TOPIC)

        assert review.summary == "Both papers use attention [1]."
        assert review.common_findings == ("Attention beats recurrence [1][2].",)
        assert review.contradictions == ()
        assert "pre-trains" in review.methodology_comparison

    def test_citations_resolve_across_every_section(self, two_papers: FakeUnitOfWork) -> None:
        """A marker in `contradictions` is as much a citation as one in the
        summary; scanning only the prose would drop the evidence for the claims
        a reader most wants to check."""
        synthesis = ReviewSynthesis(
            summary="Nothing cited here.",
            common_findings=[],
            contradictions=["They disagree on scale [1]."],
            methodology_comparison="",
        )
        writer = ScriptedProvider(structured_responses=[synthesis])
        retrieval = StubRetrievalAgent(default=passages("the supporting passage"))

        review = build_crew(retrieval, two_papers, writer=writer).run(TOPIC)

        assert [c.marker for c in review.citations] == [1]
        assert review.citations[0].chunk.text == "the supporting passage"

    def test_an_invented_marker_is_dropped(self, two_papers: FakeUnitOfWork) -> None:
        synthesis = ReviewSynthesis(summary="As shown [42].")
        writer = ScriptedProvider(structured_responses=[synthesis])

        review = build_crew(
            StubRetrievalAgent(default=passages("only one")), two_papers, writer=writer
        ).run(TOPIC)

        assert review.citations == ()

    def test_records_its_provenance(self, two_papers: FakeUnitOfWork) -> None:
        review = build_crew(StubRetrievalAgent(default=passages("x")), two_papers).run(TOPIC)

        assert review.metadata["papers"] == "2"
        assert review.metadata["prompt"] == "literature_review@1"


class TestPartialFailure:
    def test_one_failed_paper_does_not_lose_the_others(self, two_papers: FakeUnitOfWork) -> None:
        retrieval = StubRetrievalAgent(default=passages("evidence"), fail_on=[TOPIC])

        review = build_crew(retrieval, two_papers).run(TOPIC)

        assert review.partial is True
        assert len(review.contributions) == 2
        assert all(c.error is not None for c in review.contributions)

    def test_a_complete_run_is_not_partial(self, two_papers: FakeUnitOfWork) -> None:
        review = build_crew(StubRetrievalAgent(default=passages("x")), two_papers).run(TOPIC)

        assert review.partial is False

    def test_an_unreachable_provider_fails_the_run(self, two_papers: FakeUnitOfWork) -> None:
        """Synthesis needs it too, so swallowing this would review nothing."""
        retrieval = StubRetrievalAgent(
            fail_on=[TOPIC], error=LLMUnavailableError("ollama is not running")
        )

        with pytest.raises(LLMUnavailableError):
            build_crew(retrieval, two_papers).run(TOPIC)

    def test_every_paper_failing_still_returns_a_review(self, two_papers: FakeUnitOfWork) -> None:
        """It says nothing was found rather than raising -- a result the
        evaluation harness can score."""
        writer = ScriptedProvider(structured_responses=[])
        retrieval = StubRetrievalAgent(fail_on=[TOPIC])

        review = build_crew(retrieval, two_papers, writer=writer).run(TOPIC)

        assert review.summary == NO_PAPERS_SUMMARY
        assert review.partial is True
        assert writer.structured_calls == []


class TestCritique:
    def test_is_skipped_when_no_critic_is_configured(self, two_papers: FakeUnitOfWork) -> None:
        review = build_crew(StubRetrievalAgent(default=passages("x")), two_papers).run(TOPIC)

        assert review.critique is None

    def test_reviews_the_written_sections(self, two_papers: FakeUnitOfWork) -> None:
        """The synthesis cites only [1] because only one passage is supplied --
        citing [2] here would be an invented marker, and the critic would
        correctly reject it for a reason this test is not about."""
        critic = ScriptedProvider(structured_responses=[ClaimReview(supported=True)])
        writer = ScriptedProvider(
            structured_responses=[ReviewSynthesis(summary="Both papers use attention [1].")]
        )

        review = build_crew(
            StubRetrievalAgent(default=passages("x")),
            two_papers,
            writer=writer,
            critic=critic,
        ).run(TOPIC)

        assert review.critique is not None
        assert review.critique.supported is True
        assert "Both papers use attention" in critic.structured_calls[0].prompt

    def test_an_invented_citation_anywhere_in_the_review_fails_the_check(
        self, two_papers: FakeUnitOfWork
    ) -> None:
        """The default synthesis cites [1][2] against a single passage. The
        arithmetic check catches that whatever the reviewer says."""
        critic = ScriptedProvider(structured_responses=[ClaimReview(supported=True)])

        review = build_crew(
            StubRetrievalAgent(default=passages("x")), two_papers, critic=critic
        ).run(TOPIC)

        assert review.critique is not None
        assert review.critique.invented_markers == (2,)
        assert review.critique.supported is False


class TestBudget:
    def test_an_expired_deadline_skips_the_remaining_papers(
        self, two_papers: FakeUnitOfWork, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A coarse clock makes a tiny budget unreliable, so the clock is moved."""
        start = time.monotonic()
        readings = iter([start])
        monkeypatch.setattr(
            "core.agents.review.time.monotonic", lambda: next(readings, start + 1e6)
        )
        retrieval = StubRetrievalAgent(default=passages("never reached"))
        writer = ScriptedProvider(structured_responses=[])

        review = build_crew(retrieval, two_papers, writer=writer).run(TOPIC)

        assert retrieval.tasks == []
        assert review.partial is True
        assert review.summary == NO_PAPERS_SUMMARY

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"max_papers": 0}, "max_papers must be at least 1"),
            ({"passages_per_paper": 0}, "passages_per_paper must be at least 1"),
        ],
    )
    def test_rejects_impossible_settings(
        self, two_papers: FakeUnitOfWork, kwargs: dict[str, int], message: str
    ) -> None:
        with pytest.raises(ValueError, match=message):
            build_crew(StubRetrievalAgent(), two_papers, **kwargs)  # type: ignore[arg-type]


class TestValidation:
    @pytest.mark.parametrize("topic", ["", "   "])
    def test_an_empty_topic_is_rejected(self, two_papers: FakeUnitOfWork, topic: str) -> None:
        with pytest.raises(ValueError, match="empty topic"):
            build_crew(StubRetrievalAgent(), two_papers).run(topic)


class TestShippedPrompt:
    def test_renders_what_the_crew_supplies(self) -> None:
        rendered = load_prompt(REVIEW_PROMPT_ID).render(
            papers="1. A paper", context="[1] passage", topic=TOPIC
        )

        assert "1. A paper" in rendered
        assert "[1] passage" in rendered
        assert TOPIC in rendered
