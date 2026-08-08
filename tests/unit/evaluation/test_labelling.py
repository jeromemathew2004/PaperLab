"""Unit tests for LLM-assisted label generation.

No model runs here. What these pin is the part that decides whether the resulting
benchmark is *fair* rather than merely populated:

**Candidates are pooled across every retrieval strategy.** Labels drawn from one
retriever can only mark relevant what that retriever already found, so it scores
perfect recall against its own blind spot. Dense-vs-BM25-vs-hybrid is this
project's thesis, so labelling from one of them would rig the comparison the
benchmark exists to make. That property is invisible in the output — a
single-strategy dataset looks exactly like a pooled one — so it is asserted on
the calls instead.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from core.chunking.chunk import Chunk, make_chunk_id
from core.evaluation.benchmark import (
    BenchmarkQuery,
    CorpusPaper,
    RelevanceLabel,
    RetrievalBenchmark,
)
from core.evaluation.labelling import (
    GeneratedQuestion,
    LabellingConfig,
    PassageGrade,
    build_benchmark,
)
from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult
from tests.unit.agents.stubs import (
    CHECKSUM,
    OTHER_CHECKSUM,
    SchemaT,
    ScriptedProvider,
    StubRetriever,
)

CHUNKING = {"strategy": "recursive", "chunk_size": "1000", "chunk_overlap": "150"}
LONG = "x" * 400


def chunk(index: int, *, checksum: str = CHECKSUM, text: str | None = None) -> Chunk:
    return Chunk(
        id=make_chunk_id(checksum, index),
        document_checksum=checksum,
        index=index,
        text=text if text is not None else f"{LONG} passage {index}",
        page_number=index + 1,
        section=SectionKind.METHODOLOGY,
        section_title="Methods",
    )


def paper(checksum: str = CHECKSUM, chunks: int = 3) -> CorpusPaper:
    return CorpusPaper(checksum=checksum, title="A Paper", chunk_count=chunks)


def writer(*questions: str) -> ScriptedProvider:
    """A question generator that answers with each question in turn."""
    return ScriptedProvider(
        structured_responses=[
            GeneratedQuestion(answerable=bool(text), question=text) for text in questions
        ]
    )


def grader(*grades: int) -> ScriptedProvider:
    return ScriptedProvider(structured_responses=[PassageGrade(grade=value) for value in grades])


def build(
    chunks: Sequence[Chunk],
    retrievers: Sequence[StubRetriever],
    *,
    questions: Sequence[str] = ("What is the encoder depth?",),
    grades: Sequence[int] = (2,) * 20,
    papers: Sequence[CorpusPaper] | None = None,
    config: LabellingConfig | None = None,
) -> RetrievalBenchmark:
    return build_benchmark(
        chunks,
        papers or [paper()],
        retrievers,
        writer=writer(*questions),
        grader=grader(*grades),
        chunking=CHUNKING,
        config=config or LabellingConfig(max_queries_per_paper=1, candidate_k=5),
    )


class TestPooling:
    def test_every_strategy_is_asked_for_candidates(self) -> None:
        """The property the fairness of the whole benchmark rests on."""
        dense, lexical = StubRetriever(()), StubRetriever(())

        build([chunk(0)], [dense, lexical])

        assert dense.calls and lexical.calls

    def test_each_strategy_is_asked_the_generated_question(self) -> None:
        dense = StubRetriever(())

        build([chunk(0)], [dense], questions=("How deep is the encoder?",))

        assert dense.calls[0].query == "How deep is the encoder?"

    def test_the_configured_depth_is_used(self) -> None:
        dense = StubRetriever(())

        build([chunk(0)], [dense], config=LabellingConfig(candidate_k=7, max_queries_per_paper=1))

        assert dense.calls[0].k == 7

    def test_the_source_chunk_is_graded_even_if_nothing_retrieves_it(self) -> None:
        """Otherwise a question could end up with no relevant chunk purely
        because retrieval missed the passage it was written from."""
        benchmark = build([chunk(0)], [StubRetriever(())])

        assert benchmark.queries[0].relevant_chunk_ids == {make_chunk_id(CHECKSUM, 0)}

    def test_a_chunk_found_by_only_one_strategy_still_gets_labelled(self) -> None:
        """The reason pooling exists: a passage dense retrieval misses and BM25
        finds must still be able to become ground truth."""
        only_lexical = SearchResult(chunk=chunk(9), score=0.8)
        benchmark = build([chunk(0), chunk(9)], [StubRetriever(()), StubRetriever((only_lexical,))])

        assert benchmark.queries[0].relevant_chunk_ids == {
            make_chunk_id(CHECKSUM, 0),
            make_chunk_id(CHECKSUM, 9),
        }


class TestQuestionGeneration:
    def test_an_unanswerable_passage_yields_no_query(self) -> None:
        benchmark = build([chunk(0)], [StubRetriever(())], questions=("",))

        assert benchmark.queries == ()

    def test_short_chunks_are_skipped(self) -> None:
        """A heading or caption fragment tests nothing."""
        benchmark = build([chunk(0, text="Methods")], [StubRetriever(())])

        assert benchmark.queries == ()

    def test_queries_are_capped_per_paper(self) -> None:
        """One long paper must not dominate a small corpus."""
        chunks = [chunk(index) for index in range(5)]

        benchmark = build(
            chunks,
            [StubRetriever(())],
            questions=("q1?", "q2?", "q3?", "q4?", "q5?"),
            config=LabellingConfig(max_queries_per_paper=2, candidate_k=5),
        )

        assert len(benchmark.queries) == 2

    def test_each_paper_contributes(self) -> None:
        chunks = [chunk(0), chunk(0, checksum=OTHER_CHECKSUM)]

        benchmark = build(
            chunks,
            [StubRetriever(())],
            questions=("q1?", "q2?"),
            papers=[paper(), paper(OTHER_CHECKSUM)],
        )

        assert {query.paper_checksum for query in benchmark.queries} == {CHECKSUM, OTHER_CHECKSUM}


class TestGrading:
    def test_irrelevant_candidates_are_not_stored(self) -> None:
        """Storing every zero would multiply the file by the corpus size to say
        nothing."""
        benchmark = build([chunk(0)], [StubRetriever(())], grades=(0,) * 20)

        assert benchmark.queries == ()

    def test_the_grade_is_kept(self) -> None:
        benchmark = build([chunk(0)], [StubRetriever(())], grades=(1,) * 20)

        assert benchmark.queries[0].labels[0].grade == 1

    def test_a_question_nothing_answers_is_dropped(self) -> None:
        """It would score zero for every strategy and measure nothing."""
        benchmark = build([chunk(0)], [StubRetriever(())], grades=(0,) * 20)

        assert benchmark.queries == ()


class TestOutput:
    def test_nothing_is_marked_validated(self) -> None:
        """The generator does not get to decide its own labels are good."""
        benchmark = build([chunk(0)], [StubRetriever(())])

        assert all(not query.validated for query in benchmark.queries)
        assert benchmark.validated_fraction == 0.0

    def test_the_chunking_is_recorded(self) -> None:
        """Without it a stale id points at different text and no error fires."""
        assert build([chunk(0)], [StubRetriever(())]).chunking == CHUNKING

    def test_query_ids_are_unique_and_ordered(self) -> None:
        chunks = [chunk(index) for index in range(3)]

        benchmark = build(
            chunks,
            [StubRetriever(())],
            questions=("q1?", "q2?", "q3?"),
            config=LabellingConfig(max_queries_per_paper=3, candidate_k=5),
        )

        assert [query.id for query in benchmark.queries] == ["q0001", "q0002", "q0003"]

    def test_the_source_chunk_is_recorded(self) -> None:
        """So a reviewer can see what the question was written to be answered by."""
        benchmark = build([chunk(0)], [StubRetriever(())])

        assert benchmark.queries[0].source_chunk_id == make_chunk_id(CHECKSUM, 0)

    def test_an_empty_corpus_produces_an_empty_set(self) -> None:
        assert build([], [StubRetriever(())]).queries == ()


class TestTierSplit:
    def test_writing_and_grading_use_different_providers(self) -> None:
        """Questions are open-ended and go to the heavy tier; grading is the
        constrained judgement a local model does as well, and is most of the
        calls (ADR-0011)."""
        question_writer = writer("What is the encoder depth?")
        passage_grader = grader(*(2,) * 20)

        build_benchmark(
            [chunk(0)],
            [paper()],
            [StubRetriever(())],
            writer=question_writer,
            grader=passage_grader,
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=1, candidate_k=5),
        )

        assert len(question_writer.structured_calls) == 1
        assert len(passage_grader.structured_calls) >= 1


class FlakyWriter(ScriptedProvider):
    """Raises on the questions whose positions are in ``fail_on``.

    Models the failure that actually happened: a transient connection error part
    way through a labelling run that had already produced good work.
    """

    def __init__(self, questions: Sequence[str], *, fail_on: Sequence[int]) -> None:
        super().__init__(
            structured_responses=[
                GeneratedQuestion(answerable=True, question=text) for text in questions
            ]
        )
        self._fail_on = set(fail_on)
        self._position = 0

    def structured(
        self,
        prompt: str,
        schema: type[SchemaT],
        *,
        system: str | None = None,
    ) -> SchemaT:
        position, self._position = self._position, self._position + 1
        if position in self._fail_on:
            raise ConnectionError("Connection error.")
        return super().structured(prompt, schema, system=system)


class TestResilience:
    """A labelling run is hundreds of calls over tens of minutes. Losing all of
    it to one network blip is the failure this guards -- it happened."""

    def chunks(self, count: int) -> list[Chunk]:
        return [chunk(index) for index in range(count)]

    def run(
        self, writer_provider: ScriptedProvider, count: int, **config: int
    ) -> RetrievalBenchmark:
        return build_benchmark(
            self.chunks(count),
            [paper()],
            [StubRetriever(())],
            writer=writer_provider,
            grader=grader(*(2,) * 200),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=count, candidate_k=5, **config),
        )

    def test_a_transient_failure_does_not_lose_the_run(self) -> None:
        flaky = FlakyWriter(["q1?", "q2?", "q3?"], fail_on=[1])

        benchmark = self.run(flaky, 3)

        assert len(benchmark.queries) == 2

    def test_work_before_the_failure_is_kept(self) -> None:
        flaky = FlakyWriter(["q1?", "q2?"], fail_on=[1])

        benchmark = self.run(flaky, 2)

        assert benchmark.queries[0].text == "q1?"

    def test_a_backend_that_is_really_down_stops_the_run(self) -> None:
        """Ploughing on would spend the whole corpus producing nothing and then
        report an empty benchmark as a success."""
        dead = FlakyWriter(["q1?"] * 10, fail_on=range(10))

        with pytest.raises(RuntimeError, match="in a row"):
            self.run(dead, 10, max_consecutive_failures=3)

    def test_the_abort_says_how_much_was_produced(self) -> None:
        dead = FlakyWriter(["q1?"] * 10, fail_on=range(10))

        with pytest.raises(RuntimeError, match="0 queries"):
            self.run(dead, 10, max_consecutive_failures=2)

    def test_a_success_resets_the_failure_streak(self) -> None:
        """Otherwise scattered blips across a long run would abort it."""
        flaky = FlakyWriter(["q1?", "q2?", "q3?", "q4?", "q5?"], fail_on=[0, 2, 4])

        benchmark = self.run(flaky, 5, max_consecutive_failures=2)

        assert len(benchmark.queries) == 2


class TestCheckpointing:
    """``TestResilience`` covers one blip inside a run; this covers the run
    dying anyway -- a whole free-tier chain exhausted, or the process killed.
    Without a checkpoint, everything produced up to that point was previously
    thrown away, because nothing was written until the function returned."""

    def test_fires_after_each_new_query(self) -> None:
        snapshots: list[RetrievalBenchmark] = []

        build_benchmark(
            [chunk(0), chunk(1)],
            [paper()],
            [StubRetriever(())],
            writer=writer("q1?", "q2?"),
            grader=grader(*(2,) * 40),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=2, candidate_k=5),
            checkpoint=snapshots.append,
        )

        assert [len(snapshot.queries) for snapshot in snapshots] == [1, 2]

    def test_does_not_fire_for_a_rejected_question(self) -> None:
        snapshots: list[RetrievalBenchmark] = []

        build_benchmark(
            [chunk(0)],
            [paper()],
            [StubRetriever(())],
            writer=writer(""),
            grader=grader(),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=1, candidate_k=5),
            checkpoint=snapshots.append,
        )

        assert snapshots == []


class TestResume:
    """Continuing from a checkpoint must never re-label, or re-pay for, a chunk
    a prior attempt already covered."""

    def existing(
        self, *, chunk_id: str, query_id: str = "q0001", validated: bool = False
    ) -> RetrievalBenchmark:
        return RetrievalBenchmark(
            schema_version=1,
            chunking=CHUNKING,
            papers=(paper(),),
            queries=(
                BenchmarkQuery(
                    id=query_id,
                    text="Existing question?",
                    labels=(RelevanceLabel(chunk_id=chunk_id, grade=2),),
                    source_chunk_id=chunk_id,
                    paper_checksum=CHECKSUM,
                    validated=validated,
                ),
            ),
        )

    def test_the_already_labelled_chunk_is_not_relabelled(self) -> None:
        already = self.existing(chunk_id=make_chunk_id(CHECKSUM, 0))
        question_writer = writer("q2?")

        build_benchmark(
            [chunk(0), chunk(1)],
            [paper()],
            [StubRetriever(())],
            writer=question_writer,
            grader=grader(*(2,) * 20),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=2, candidate_k=5),
            resume=already,
        )

        assert len(question_writer.structured_calls) == 1

    def test_resumed_and_new_queries_are_both_kept(self) -> None:
        already = self.existing(chunk_id=make_chunk_id(CHECKSUM, 0))

        benchmark = build_benchmark(
            [chunk(0), chunk(1)],
            [paper()],
            [StubRetriever(())],
            writer=writer("q2?"),
            grader=grader(*(2,) * 20),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=2, candidate_k=5),
            resume=already,
        )

        assert len(benchmark.queries) == 2

    def test_a_resumed_query_keeps_its_own_validated_flag(self) -> None:
        """A human may have hand-validated it since the checkpoint was written;
        continuing the run must not discard that."""
        already = self.existing(chunk_id=make_chunk_id(CHECKSUM, 0), validated=True)

        benchmark = build_benchmark(
            [chunk(0)],
            [paper()],
            [StubRetriever(())],
            writer=writer(),
            grader=grader(),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=1, candidate_k=5),
            resume=already,
        )

        assert benchmark.queries[0].validated is True

    def test_new_query_ids_continue_after_the_resumed_ones(self) -> None:
        already = self.existing(chunk_id=make_chunk_id(CHECKSUM, 0))

        benchmark = build_benchmark(
            [chunk(0), chunk(1)],
            [paper()],
            [StubRetriever(())],
            writer=writer("q2?"),
            grader=grader(*(2,) * 20),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=2, candidate_k=5),
            resume=already,
        )

        assert [query.id for query in benchmark.queries] == ["q0001", "q0002"]

    def test_a_chunking_mismatch_is_refused(self) -> None:
        """A different chunker means the same chunk id points at different
        text -- silently mixing labels from two chunkings would corrupt the
        set rather than merely miss some."""
        already = self.existing(chunk_id=make_chunk_id(CHECKSUM, 0))
        other_chunking = {**CHUNKING, "chunk_size": "500"}

        with pytest.raises(ValueError, match="chunking"):
            build_benchmark(
                [chunk(0)],
                [paper()],
                [StubRetriever(())],
                writer=writer(),
                grader=grader(),
                chunking=other_chunking,
                resume=already,
            )

    def test_the_least_covered_paper_goes_first(self) -> None:
        """A run that always started from the same fixed paper order would keep
        dying (rate limits) partway through the same early papers on every
        resume and never reach the rest -- observed live: 11 of 17 papers still
        had zero queries after eight successive resumed runs, all fixed-order.
        """
        covered, uncovered = paper(CHECKSUM), paper(OTHER_CHECKSUM)
        already = RetrievalBenchmark(
            schema_version=1,
            chunking=CHUNKING,
            papers=(covered, uncovered),
            queries=(
                BenchmarkQuery(
                    id="q0001",
                    text="Existing question?",
                    labels=(RelevanceLabel(chunk_id=make_chunk_id(CHECKSUM, 0), grade=2),),
                    source_chunk_id=make_chunk_id(CHECKSUM, 0),
                    paper_checksum=CHECKSUM,
                ),
            ),
        )

        benchmark = build_benchmark(
            [chunk(1, checksum=CHECKSUM), chunk(0, checksum=OTHER_CHECKSUM)],
            [covered, uncovered],  # covered listed first -- order alone must not decide
            [StubRetriever(())],
            writer=writer("q2?"),
            grader=grader(*(2,) * 20),
            chunking=CHUNKING,
            config=LabellingConfig(max_queries_per_paper=1, candidate_k=5),
            resume=already,
        )

        assert benchmark.queries[1].paper_checksum == OTHER_CHECKSUM


@pytest.mark.parametrize("grade", [-1, 3])
def test_the_grade_schema_refuses_values_off_the_scale(grade: int) -> None:
    """The scale is 0-2; a model returning 5 is a bug, not a very relevant chunk."""
    with pytest.raises(ValueError):
        PassageGrade(grade=grade)
