"""Unit tests for the paper comparison crew.

What this crew owns, and what the review crew does not, is **selection by the
caller**. So the tests that matter here are the ones about honouring exactly the
papers that were asked for: that every named paper is researched, in the order
named, that a repeated id is one paper rather than two, and above all that an id
naming nothing is an error rather than a quietly smaller comparison — a
comparison of two of the three papers you asked for has answered a different
question.

The rest — fair merging, partial failure, budget exhaustion — is the shared
per-paper fan-out in :mod:`core.agents.papers`, exercised here through the
comparison because that is where a regression would surface for a user.

The retrieval agent is stubbed per paper and the critique agent is real against
a scripted provider, matching the review's tests.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence

import pytest

from core.agents import compare as compare_module
from core.agents import papers as papers_module
from core.agents.compare import (
    DEFAULT_FOCUS,
    NO_PASSAGES_OVERVIEW,
    ComparisonSynthesis,
    PaperComparisonCrew,
    UnknownPapersError,
)
from core.agents.critique import ClaimReview, CritiqueAgent
from core.agents.orchestrator import Budget
from core.agents.retrieval import RetrievalAgent
from core.agents.state import Finding
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMUnavailableError
from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult
from tests.unit.agents.stubs import (
    CHECKSUM,
    OTHER_CHECKSUM,
    FakeUnitOfWork,
    ScriptedProvider,
    passages,
)

THIRD_CHECKSUM = "c" * 64

COMPARE_PROMPT = Prompt(
    id="comparison",
    version=1,
    description="Test comparison prompt.",
    system="Compare the papers.",
    template="Papers:\n{papers}\n\nPassages:\n{context}\n\nFocus: {focus}",
)
CRITIQUE_PROMPT = Prompt(
    id="critique",
    version=1,
    description="Test critique prompt.",
    system="Review the answer.",
    template="Passages:\n{context}\n\nQuestion: {question}\n\nAnswer:\n{answer}",
)

SYNTHESIS = ComparisonSynthesis(
    overview="Both papers model sequences [1].",
    methods="One uses attention [1], the other recurrence [2].",
    results="28.4 BLEU [1] against 26.1 [2].",
    conclusions="Both claim state of the art [1][2].",
    agreements=["Attention helps [1][2]."],
    disagreements=[],
)


class PerPaperRetrievalAgent(RetrievalAgent):
    """Answers with passages chosen by *which paper* the branch was restricted to.

    The shared stub keys on the task, which every comparison branch shares — the
    focus is the same for all of them. Keying on the corpus filter instead is
    what lets a test tell one paper's contribution from another's, which is the
    whole subject of this module.
    """

    def __init__(
        self,
        by_checksum: dict[str, Sequence[SearchResult]] | None = None,
        *,
        fail_on: Sequence[str] = (),
        error: Exception | None = None,
        sufficient: bool = True,
    ) -> None:
        self._by_checksum = {key: tuple(found) for key, found in (by_checksum or {}).items()}
        self._fail_on = set(fail_on)
        self._error = error or RuntimeError("retrieval backend unavailable")
        self._sufficient = sufficient
        self.tasks: list[str] = []
        self.filters: list[tuple[str, ...] | None] = []

    def run(
        self,
        task: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Finding:
        self.tasks.append(task)
        restricted = tuple(document_checksums) if document_checksums else None
        self.filters.append(restricted)
        checksum = restricted[0] if restricted else ""
        if checksum in self._fail_on:
            raise self._error
        return Finding(
            task=task,
            queries=(task,),
            passages=self._by_checksum.get(checksum, ()),
            sufficient=self._sufficient,
        )


@pytest.fixture
def corpus() -> FakeUnitOfWork:
    """Three indexed papers, so "some but not all" is expressible."""
    uow = FakeUnitOfWork()
    uow.papers.add(checksum=CHECKSUM, title="Attention Is All You Need")
    uow.papers.add(checksum=OTHER_CHECKSUM, title="BERT")
    uow.papers.add(checksum=THIRD_CHECKSUM, title="GPT")
    return uow


def paper_id(uow: FakeUnitOfWork, checksum: str) -> uuid.UUID:
    paper = uow.papers.get_by_checksum(checksum)
    assert paper is not None
    return paper.id


def build_crew(
    retrieval: RetrievalAgent,
    uow: FakeUnitOfWork,
    *,
    writer: ScriptedProvider | None = None,
    critic: ScriptedProvider | None = None,
    budget: Budget | None = None,
    passages_per_paper: int = 3,
) -> PaperComparisonCrew:
    return PaperComparisonCrew(
        retrieval,
        writer or ScriptedProvider(structured_responses=[SYNTHESIS]),
        uow,
        critique=(CritiqueAgent(critic, prompt=CRITIQUE_PROMPT) if critic else None),
        prompt=COMPARE_PROMPT,
        budget=budget,
        passages_per_paper=passages_per_paper,
    )


def expire_after_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every clock reading after the deadline is set fall past it.

    A tiny ``max_wall_seconds`` would not do -- ``Budget`` rejects a
    non-positive one, and ``time.monotonic()`` is coarse enough (~15ms on
    Windows) that a nanosecond budget reads as not-yet-expired, so the test
    would silently assert nothing. Both modules are patched because
    :mod:`core.agents.compare` sets the deadline and
    :mod:`core.agents.papers` is what checks it.
    """
    start = time.monotonic()
    readings = iter([start])
    advanced = lambda: next(readings, start + 1e6)  # noqa: E731
    monkeypatch.setattr(compare_module.time, "monotonic", advanced)
    monkeypatch.setattr(papers_module.time, "monotonic", advanced)


def two_paper_agent() -> PerPaperRetrievalAgent:
    return PerPaperRetrievalAgent(
        {
            CHECKSUM: passages("attention passage", checksum=CHECKSUM),
            OTHER_CHECKSUM: passages("bert passage", checksum=OTHER_CHECKSUM),
        }
    )


class TestSelectionIsTheCallers:
    def test_every_named_paper_is_researched(self, corpus: FakeUnitOfWork) -> None:
        agent = two_paper_agent()
        build_crew(agent, corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert agent.filters == [(CHECKSUM,), (OTHER_CHECKSUM,)]

    def test_each_branch_is_restricted_to_one_paper(self, corpus: FakeUnitOfWork) -> None:
        """A branch seeing the whole corpus would attribute another paper's
        passage to the paper it is meant to be describing."""
        agent = two_paper_agent()
        build_crew(agent, corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert all(restricted is not None and len(restricted) == 1 for restricted in agent.filters)

    def test_papers_keep_the_order_they_were_named(self, corpus: FakeUnitOfWork) -> None:
        """The prompt numbers papers by position, so "paper 2" must mean the
        second one the caller asked for."""
        comparison = build_crew(two_paper_agent(), corpus).run(
            [paper_id(corpus, OTHER_CHECKSUM), paper_id(corpus, CHECKSUM)]
        )

        assert [paper.checksum for paper in comparison.papers] == [OTHER_CHECKSUM, CHECKSUM]

    def test_a_repeated_id_is_one_paper(self, corpus: FakeUnitOfWork) -> None:
        agent = two_paper_agent()
        first, second = paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)
        comparison = build_crew(agent, corpus).run([first, second, first])

        assert len(comparison.papers) == 2
        assert len(agent.filters) == 2


class TestUnknownPapersAreAnError:
    """Unlike a review, which legitimately finds fewer papers than allowed."""

    def test_an_unknown_id_stops_the_run(self, corpus: FakeUnitOfWork) -> None:
        missing = uuid.uuid4()

        with pytest.raises(UnknownPapersError):
            build_crew(two_paper_agent(), corpus).run([paper_id(corpus, CHECKSUM), missing])

    def test_the_error_names_the_missing_id(self, corpus: FakeUnitOfWork) -> None:
        """An operator cannot fix "a paper was missing"."""
        missing = uuid.uuid4()

        with pytest.raises(UnknownPapersError) as error:
            build_crew(two_paper_agent(), corpus).run([paper_id(corpus, CHECKSUM), missing])

        assert str(missing) in str(error.value)
        assert error.value.missing == (missing,)

    def test_nothing_is_researched_before_the_check(self, corpus: FakeUnitOfWork) -> None:
        """Resolution happens first, so a bad request costs no retrieval."""
        agent = two_paper_agent()

        with pytest.raises(UnknownPapersError):
            build_crew(agent, corpus).run([paper_id(corpus, CHECKSUM), uuid.uuid4()])

        assert agent.filters == []


class TestArgumentValidation:
    def test_one_paper_is_not_a_comparison(self, corpus: FakeUnitOfWork) -> None:
        with pytest.raises(ValueError, match="at least 2"):
            build_crew(two_paper_agent(), corpus).run([paper_id(corpus, CHECKSUM)])

    def test_the_same_paper_twice_is_not_a_comparison(self, corpus: FakeUnitOfWork) -> None:
        identifier = paper_id(corpus, CHECKSUM)

        with pytest.raises(ValueError, match="at least 2"):
            build_crew(two_paper_agent(), corpus).run([identifier, identifier])

    def test_a_blank_focus_is_rejected(self, corpus: FakeUnitOfWork) -> None:
        with pytest.raises(ValueError, match="empty focus"):
            build_crew(two_paper_agent(), corpus).run(
                [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)], focus="   "
            )

    def test_passages_per_paper_must_be_positive(self, corpus: FakeUnitOfWork) -> None:
        with pytest.raises(ValueError, match="passages_per_paper"):
            build_crew(two_paper_agent(), corpus, passages_per_paper=0)


class TestFocus:
    def test_an_absent_focus_uses_the_product_default(self, corpus: FakeUnitOfWork) -> None:
        agent = two_paper_agent()
        comparison = build_crew(agent, corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert comparison.focus == DEFAULT_FOCUS
        assert agent.tasks == [DEFAULT_FOCUS, DEFAULT_FOCUS]

    def test_a_given_focus_is_what_every_branch_retrieves_for(self, corpus: FakeUnitOfWork) -> None:
        agent = two_paper_agent()
        build_crew(agent, corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)],
            focus="  training data  ",
        )

        assert agent.tasks == ["training data", "training data"]


class TestCoverage:
    def test_every_paper_reaches_the_prompt(self, corpus: FakeUnitOfWork) -> None:
        """The failure this guards is a comparison whose evidence is all one
        paper — which reads as a comparison but is not one."""
        writer = ScriptedProvider(structured_responses=[SYNTHESIS])
        build_crew(two_paper_agent(), corpus, writer=writer).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        prompt = writer.structured_calls[0].prompt
        assert "attention passage" in prompt
        assert "bert passage" in prompt

    def test_both_paper_titles_are_labelled_in_the_prompt(self, corpus: FakeUnitOfWork) -> None:
        writer = ScriptedProvider(structured_responses=[SYNTHESIS])
        build_crew(two_paper_agent(), corpus, writer=writer).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        prompt = writer.structured_calls[0].prompt
        assert "Attention Is All You Need" in prompt
        assert "BERT" in prompt

    def test_passages_per_paper_is_honoured(self, corpus: FakeUnitOfWork) -> None:
        agent = PerPaperRetrievalAgent(
            {
                CHECKSUM: passages("a1", "a2", "a3", "a4", checksum=CHECKSUM),
                OTHER_CHECKSUM: passages("b1", "b2", "b3", "b4", checksum=OTHER_CHECKSUM),
            }
        )
        comparison = build_crew(agent, corpus, passages_per_paper=2).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert all(len(c.passages) == 2 for c in comparison.contributions)


class TestPartialFailure:
    def test_one_paper_failing_costs_only_its_own_contribution(
        self, corpus: FakeUnitOfWork
    ) -> None:
        agent = PerPaperRetrievalAgent(
            {OTHER_CHECKSUM: passages("bert passage", checksum=OTHER_CHECKSUM)},
            fail_on=[CHECKSUM],
        )
        comparison = build_crew(agent, corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert comparison.partial is True
        assert comparison.contributions[0].error is not None
        assert comparison.contributions[1].passages

    def test_a_complete_run_is_not_partial(self, corpus: FakeUnitOfWork) -> None:
        comparison = build_crew(two_paper_agent(), corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert comparison.partial is False

    def test_an_unusable_backend_fails_the_run(self, corpus: FakeUnitOfWork) -> None:
        """Synthesis needs the same provider, so continuing would compare papers
        it never read."""
        agent = PerPaperRetrievalAgent(fail_on=[CHECKSUM], error=LLMUnavailableError("no daemon"))

        with pytest.raises(LLMUnavailableError):
            build_crew(agent, corpus).run(
                [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
            )

    def test_a_spent_budget_abandons_the_remaining_papers(
        self, corpus: FakeUnitOfWork, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        expire_after_start(monkeypatch)
        comparison = build_crew(two_paper_agent(), corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert comparison.partial is True
        assert comparison.overview == NO_PASSAGES_OVERVIEW


class TestNoPassages:
    def test_an_empty_result_costs_no_model_call(self, corpus: FakeUnitOfWork) -> None:
        """With nothing retrieved the prompt's rules can only produce a refusal,
        and asking for one invites the model to compare from memory."""
        writer = ScriptedProvider(structured_responses=[])
        comparison = build_crew(PerPaperRetrievalAgent(), corpus, writer=writer).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert comparison.overview == NO_PASSAGES_OVERVIEW
        assert writer.structured_calls == []
        assert comparison.metadata["model_call"] == "false"

    def test_the_papers_are_still_reported(self, corpus: FakeUnitOfWork) -> None:
        comparison = build_crew(PerPaperRetrievalAgent(), corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert len(comparison.contributions) == 2


class TestCitations:
    def test_markers_resolve_against_the_merged_passages(self, corpus: FakeUnitOfWork) -> None:
        comparison = build_crew(two_paper_agent(), corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert {citation.marker for citation in comparison.citations} == {1, 2}

    def test_a_marker_only_in_a_list_field_still_resolves(self, corpus: FakeUnitOfWork) -> None:
        """A citation in ``agreements`` is as checkable as one in ``overview``;
        scanning only the prose would drop the evidence for exactly the claims a
        reader checks first."""
        writer = ScriptedProvider(
            structured_responses=[
                ComparisonSynthesis(
                    overview="They differ.",
                    agreements=["Both use large corpora [2]."],
                )
            ]
        )
        comparison = build_crew(two_paper_agent(), corpus, writer=writer).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert [citation.marker for citation in comparison.citations] == [2]


class TestCritique:
    def test_the_written_comparison_is_checked(self, corpus: FakeUnitOfWork) -> None:
        critic = ScriptedProvider(
            structured_responses=[ClaimReview(supported=True, unsupported_claims=[])]
        )
        comparison = build_crew(two_paper_agent(), corpus, critic=critic).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert comparison.critique is not None
        assert comparison.critique.supported is True

    def test_no_critic_means_no_critique(self, corpus: FakeUnitOfWork) -> None:
        comparison = build_crew(two_paper_agent(), corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        assert comparison.critique is None


class TestPayload:
    def test_it_carries_every_axis(self, corpus: FakeUnitOfWork) -> None:
        payload = (
            build_crew(two_paper_agent(), corpus)
            .run([paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)])
            .to_payload()
        )

        assert set(payload) == {
            "focus",
            "overview",
            "methods",
            "results",
            "conclusions",
            "agreements",
            "disagreements",
            "partial",
            "papers",
            "citations",
            "critique",
        }

    def test_passages_are_left_out(self, corpus: FakeUnitOfWork) -> None:
        """They are large and already reachable through the papers' chunks."""
        payload = (
            build_crew(two_paper_agent(), corpus)
            .run([paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)])
            .to_payload()
        )

        assert "passages" not in payload

    def test_each_paper_reports_what_it_contributed(self, corpus: FakeUnitOfWork) -> None:
        payload = (
            build_crew(two_paper_agent(), corpus)
            .run([paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)])
            .to_payload()
        )

        assert [paper["title"] for paper in payload["papers"]] == [
            "Attention Is All You Need",
            "BERT",
        ]
        assert all(paper["passages_used"] == 1 for paper in payload["papers"])


class TestShippedPrompt:
    def test_the_real_prompt_renders_with_what_the_crew_supplies(self) -> None:
        """A placeholder the crew does not pass would fail only at run time, on
        a job the user is already waiting for."""
        prompt = load_prompt("comparison")

        rendered = prompt.render(papers="1. A", context="[1] text", focus="methods")

        assert "methods" in rendered
        assert prompt.system


class TestTrace:
    def test_selection_and_synthesis_are_recorded(self, corpus: FakeUnitOfWork) -> None:
        comparison = build_crew(two_paper_agent(), corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        steps = [event.step for event in comparison.trace]
        assert "select" in steps
        assert "synthesize" in steps

    def test_a_failed_paper_is_named_in_the_trace(self, corpus: FakeUnitOfWork) -> None:
        agent = PerPaperRetrievalAgent(
            {OTHER_CHECKSUM: passages("bert", checksum=OTHER_CHECKSUM)}, fail_on=[CHECKSUM]
        )
        comparison = build_crew(agent, corpus).run(
            [paper_id(corpus, CHECKSUM), paper_id(corpus, OTHER_CHECKSUM)]
        )

        failures = [event for event in comparison.trace if event.step == "paper_failed"]
        assert len(failures) == 1
        assert "Attention" in failures[0].detail["paper"]
