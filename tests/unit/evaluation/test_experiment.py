"""Unit tests for running and persisting a retrieval experiment.

The retriever is stubbed and the unit of work is an in-memory fake, so these
are about the orchestration -- that the right benchmark gets scored, that the
Experiment and Evaluation rows are written atomically, and that the report's
numbers land in the JSONB shape unchanged -- not about real retrieval or a
real database.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar, cast

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.chunking.chunk import make_chunk_id
from core.db import models
from core.db.repositories import (
    ChunkRepository,
    ExperimentRepository,
    IndexVersionRepository,
    PaperRepository,
)
from core.db.unit_of_work import UnitOfWork
from core.engine import RAGEngine
from core.evaluation.benchmark import (
    DEFAULT_DATASET,
    BenchmarkQuery,
    RelevanceLabel,
    RetrievalBenchmark,
    write_benchmark,
)
from core.evaluation.experiment import run_generation_experiment, run_retrieval_experiment
from core.evaluation.generation import ClaimJudgement, FaithfulnessJudgement, RelevanceJudgement
from core.evaluation.metrics import DEFAULT_K
from core.generation.answer import Answer
from core.generation.base import PipelineStrategy
from core.llm.base import LLMProvider
from core.llm.cache import JudgeCache
from core.parser.document import SectionKind
from tests.unit.agents.stubs import CHECKSUM, ScriptedProvider, StubRetriever, passages

_NO_SESSION = cast(Session, None)

SchemaT = TypeVar("SchemaT", bound=BaseModel)

CHUNKING = {"strategy": "recursive", "chunk_size": "1000", "chunk_overlap": "150"}


def a_benchmark() -> RetrievalBenchmark:
    return RetrievalBenchmark(
        schema_version=1,
        chunking=CHUNKING,
        papers=(),
        queries=(
            BenchmarkQuery(
                id="q0001",
                text="What is X?",
                labels=(RelevanceLabel(chunk_id=make_chunk_id(CHECKSUM, 0), grade=2),),
                source_chunk_id=make_chunk_id(CHECKSUM, 0),
                paper_checksum=CHECKSUM,
            ),
        ),
    )


class FakeExperimentRepository(ExperimentRepository):
    """An in-memory ``experiment``/``evaluation`` table.

    Subclasses the real repository, like every other fake in this project's
    test suite, so mypy catches interface drift rather than a duck-typed
    stand-in silently diverging from it.
    """

    def __init__(self) -> None:
        super().__init__(_NO_SESSION)
        self.experiments: dict[uuid.UUID, models.Experiment] = {}
        self.evaluations: dict[uuid.UUID, models.Evaluation] = {}

    def create(self, *, pipeline_config: dict[str, Any], dataset_ref: str) -> models.Experiment:
        experiment = models.Experiment(
            id=uuid.uuid4(), pipeline_config=pipeline_config, dataset_ref=dataset_ref
        )
        self.experiments[experiment.id] = experiment
        return experiment

    def record_evaluation(
        self, experiment_id: uuid.UUID, *, metrics: dict[str, Any]
    ) -> models.Evaluation:
        evaluation = models.Evaluation(
            id=uuid.uuid4(), experiment_id=experiment_id, metrics=metrics
        )
        self.evaluations[experiment_id] = evaluation
        return evaluation


@dataclass
class FakeUnitOfWork:
    """One persistent fake experiment repository, reopened per transaction."""

    experiments: FakeExperimentRepository = field(default_factory=FakeExperimentRepository)
    transactions: int = 0

    @contextmanager
    def __call__(self) -> Iterator[UnitOfWork]:
        self.transactions += 1
        yield UnitOfWork(
            papers=cast(PaperRepository, None),
            chunks=cast(ChunkRepository, None),
            index_versions=cast(IndexVersionRepository, None),
            experiments=self.experiments,
        )


def write(tmp_path: Path, benchmark: RetrievalBenchmark) -> str:
    path = tmp_path / "bench.json"
    write_benchmark(benchmark, path)
    return str(path)


class TestRunRetrievalExperiment:
    def test_persists_an_experiment_with_the_given_config(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()
        config = {"retriever": "hybrid", "reranker": None}

        experiment = run_retrieval_experiment(
            StubRetriever(passages("x")),
            uow,
            pipeline_config=config,
            dataset_ref=write(tmp_path, a_benchmark()),
        )

        assert uow.experiments.experiments[experiment.id].pipeline_config == config

    def test_persists_the_dataset_ref(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()
        ref = write(tmp_path, a_benchmark())

        experiment = run_retrieval_experiment(
            StubRetriever(()), uow, pipeline_config={"retriever": "dense"}, dataset_ref=ref
        )

        assert uow.experiments.experiments[experiment.id].dataset_ref == ref

    def test_the_evaluation_is_written_alongside_the_experiment(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()

        experiment = run_retrieval_experiment(
            StubRetriever(()),
            uow,
            pipeline_config={"retriever": "dense"},
            dataset_ref=write(tmp_path, a_benchmark()),
        )

        assert experiment.id in uow.experiments.evaluations

    def test_the_metrics_are_self_describing_by_depth(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()

        experiment = run_retrieval_experiment(
            StubRetriever(()),
            uow,
            pipeline_config={"retriever": "dense"},
            dataset_ref=write(tmp_path, a_benchmark()),
            k=5,
        )

        metrics = uow.experiments.evaluations[experiment.id].metrics
        assert set(metrics) == {"recall_at_5", "precision_at_5", "mrr", "ndcg_at_5"}

    def test_a_perfect_retriever_scores_a_perfect_report(self, tmp_path: Path) -> None:
        """The chunk the sole query wants is exactly what the retriever finds."""
        uow = FakeUnitOfWork()
        found = passages("the answer to X", checksum=CHECKSUM)

        experiment = run_retrieval_experiment(
            StubRetriever(found),
            uow,
            pipeline_config={"retriever": "dense"},
            dataset_ref=write(tmp_path, a_benchmark()),
        )

        metrics = uow.experiments.evaluations[experiment.id].metrics
        assert metrics[f"recall_at_{DEFAULT_K}"] == 1.0
        assert metrics["mrr"] == 1.0

    def test_missing_everything_scores_zero(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()

        experiment = run_retrieval_experiment(
            StubRetriever(()),
            uow,
            pipeline_config={"retriever": "dense"},
            dataset_ref=write(tmp_path, a_benchmark()),
        )

        metrics = uow.experiments.evaluations[experiment.id].metrics
        assert metrics[f"recall_at_{DEFAULT_K}"] == 0.0

    def test_no_dataset_ref_uses_the_default_benchmark(self) -> None:
        """Exercises the fallback path -- needs the real committed benchmark
        file, so no tmp_path fixture."""
        uow = FakeUnitOfWork()

        experiment = run_retrieval_experiment(
            StubRetriever(()), uow, pipeline_config={"retriever": "dense"}
        )

        assert uow.experiments.experiments[experiment.id].dataset_ref == str(DEFAULT_DATASET)

    def test_a_missing_dataset_file_raises(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()

        with pytest.raises(FileNotFoundError):
            run_retrieval_experiment(
                StubRetriever(()),
                uow,
                pipeline_config={"retriever": "dense"},
                dataset_ref=str(tmp_path / "absent.json"),
            )


class StubPipelineStrategy(PipelineStrategy):
    """Answers every question with the same canned :class:`Answer`."""

    def __init__(self, answer: Answer | None = None) -> None:
        self._answer = answer or Answer(question="?", text="An answer.")
        self.calls = 0

    @property
    def name(self) -> str:
        return "stub"

    def run(
        self,
        question: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Answer:
        self.calls += 1
        return self._answer


class CountingJudge(LLMProvider):
    """Always returns the same canned judgement; counts ``structured()`` calls."""

    def __init__(self) -> None:
        self.calls = 0

    @property
    def name(self) -> str:
        return "counting"

    @property
    def model_id(self) -> str:
        return "counting-model"

    @property
    def supports_tools(self) -> bool:
        return False

    @property
    def chat_model(self) -> BaseChatModel:  # pragma: no cover - never reached
        raise AssertionError("The judge must go through structured().")

    def validate(self) -> None:
        return None

    def structured(
        self, prompt: str, schema: type[SchemaT], *, system: str | None = None
    ) -> SchemaT:
        self.calls += 1
        result: BaseModel = (
            FaithfulnessJudgement(claims=[])
            if schema is FaithfulnessJudgement
            else RelevanceJudgement(grade=2)
        )
        return cast(SchemaT, result)


def judgements(
    *, supported: bool = True, grade: int = 2
) -> list[FaithfulnessJudgement | RelevanceJudgement]:
    """One (Faithfulness, Relevance) judgement pair -- what one query, one repeat needs."""
    return [
        FaithfulnessJudgement(claims=[ClaimJudgement(claim="a claim", supported=supported)]),
        RelevanceJudgement(grade=grade),
    ]


class TestRunGenerationExperiment:
    def test_persists_an_experiment_with_the_given_config(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()
        config = {"retriever": "hybrid", "pipeline": "linear"}

        experiment = run_generation_experiment(
            RAGEngine(StubPipelineStrategy()),
            ScriptedProvider(structured_responses=judgements() * 3),
            uow,
            pipeline_config=config,
            cache=JudgeCache(),
            dataset_ref=write(tmp_path, a_benchmark()),
            repeats=3,
        )

        assert uow.experiments.experiments[experiment.id].pipeline_config == config

    def test_reports_mean_std_and_observations(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()

        experiment = run_generation_experiment(
            RAGEngine(StubPipelineStrategy()),
            ScriptedProvider(structured_responses=judgements() * 3),
            uow,
            pipeline_config={"pipeline": "linear"},
            cache=JudgeCache(),
            dataset_ref=write(tmp_path, a_benchmark()),
            repeats=3,
        )

        metrics = uow.experiments.evaluations[experiment.id].metrics
        assert metrics["faithfulness_mean"] == 1.0
        assert metrics["faithfulness_std"] == 0.0
        assert metrics["faithfulness_observations"] == [1.0, 1.0, 1.0]
        assert metrics["relevance_mean"] == 1.0
        assert len(metrics["latency_observations"]) == 3

    def test_a_varying_score_produces_a_nonzero_std(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()
        varying = [
            *judgements(supported=True),
            *judgements(supported=False),
            *judgements(supported=True),
        ]

        experiment = run_generation_experiment(
            RAGEngine(StubPipelineStrategy()),
            ScriptedProvider(structured_responses=varying),
            uow,
            pipeline_config={"pipeline": "linear"},
            cache=JudgeCache(),
            dataset_ref=write(tmp_path, a_benchmark()),
            repeats=3,
        )

        metrics = uow.experiments.evaluations[experiment.id].metrics
        assert metrics["faithfulness_observations"] == [1.0, 0.0, 1.0]
        assert metrics["faithfulness_std"] > 0.0

    def test_scores_retrieval_once_from_the_first_repeats_reranked_chunks(
        self, tmp_path: Path
    ) -> None:
        """A perfect retrieval outcome, scored from the stub engine's answer."""
        uow = FakeUnitOfWork()
        answer = Answer(
            question="What is X?",
            text="X.",
            reranked_chunks=passages("the answer to X", checksum=CHECKSUM),
        )

        experiment = run_generation_experiment(
            RAGEngine(StubPipelineStrategy(answer)),
            ScriptedProvider(structured_responses=judgements() * 3),
            uow,
            pipeline_config={"pipeline": "linear"},
            cache=JudgeCache(),
            dataset_ref=write(tmp_path, a_benchmark()),
            repeats=3,
        )

        metrics = uow.experiments.evaluations[experiment.id].metrics
        assert metrics[f"recall_at_{DEFAULT_K}"] == 1.0
        assert metrics["mrr"] == 1.0

    def test_repeats_must_be_at_least_one(self, tmp_path: Path) -> None:
        uow = FakeUnitOfWork()

        with pytest.raises(ValueError, match="repeats"):
            run_generation_experiment(
                RAGEngine(StubPipelineStrategy()),
                ScriptedProvider(),
                uow,
                pipeline_config={"pipeline": "linear"},
                cache=JudgeCache(),
                dataset_ref=write(tmp_path, a_benchmark()),
                repeats=0,
            )

    def test_only_the_first_repeat_participates_in_caching(self, tmp_path: Path) -> None:
        """A rerun of an unchanged experiment gets one free repeat; the other
        `repeats - 1` stay genuinely independent, uncached calls -- the exact
        contract core.llm.cache promises."""
        engine = RAGEngine(StubPipelineStrategy())
        judge = CountingJudge()
        cache = JudgeCache()
        ref = write(tmp_path, a_benchmark())
        config = {"pipeline": "linear"}

        run_generation_experiment(
            engine,
            judge,
            FakeUnitOfWork(),
            pipeline_config=config,
            cache=cache,
            dataset_ref=ref,
            repeats=3,
        )
        assert judge.calls == 6, "1 query x 3 repeats x (faithfulness + relevance)"

        run_generation_experiment(
            engine,
            judge,
            FakeUnitOfWork(),
            pipeline_config=config,
            cache=cache,
            dataset_ref=ref,
            repeats=3,
        )
        assert judge.calls == 10, "+4 only: repeat 1 was a cache hit, repeats 2-3 stayed fresh"
