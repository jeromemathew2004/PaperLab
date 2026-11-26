"""Unit tests for running and persisting a retrieval experiment.

The retriever is stubbed and the unit of work is an in-memory fake, so these
are about the orchestration -- that the right benchmark gets scored, that the
Experiment and Evaluation rows are written atomically, and that the report's
numbers land in the JSONB shape unchanged -- not about real retrieval or a
real database.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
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
from core.evaluation.benchmark import (
    DEFAULT_DATASET,
    BenchmarkQuery,
    RelevanceLabel,
    RetrievalBenchmark,
    write_benchmark,
)
from core.evaluation.experiment import run_retrieval_experiment
from core.evaluation.metrics import DEFAULT_K
from tests.unit.agents.stubs import CHECKSUM, StubRetriever, passages

_NO_SESSION = cast(Session, None)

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
