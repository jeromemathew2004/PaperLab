"""Running an experiment, and reading what was run and how it scored.

``system_design_document.md`` §7. Retrieval-only is the original v1 scope;
setting ``pipeline`` runs the full question-answering path instead and adds
Faithfulness/Answer Relevance/latency -- see :mod:`core.evaluation.experiment`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core.db import models
from core.evaluation.experiment import MIN_REPEATS
from core.evaluation.metrics import DEFAULT_K

__all__ = ["EvaluationResponse", "ExperimentResponse", "ExperimentRunRequest"]


class ExperimentRunRequest(BaseModel):
    """Which strategy to score, and against what."""

    model_config = ConfigDict(extra="forbid")

    retriever: str = Field(description="A registered retrieval strategy: dense, bm25, or hybrid.")
    reranker: str | None = Field(
        default=None,
        description="A registered reranker, or unset to skip reranking.",
    )
    pipeline: str | None = Field(
        default=None,
        description="A registered pipeline strategy (linear, agentic) to run the full "
        "question-answering path through, scoring Faithfulness/Answer Relevance/latency "
        "in addition to retrieval. Unset scores retrieval only, as in v1.",
    )
    repeats: int = Field(
        default=MIN_REPEATS,
        ge=1,
        description="How many times to repeat the stochastic (Faithfulness/Relevance/"
        "latency) measurements and report as mean +/- std (PRD.md §9). Only used when "
        "pipeline is set.",
    )
    dataset: str | None = Field(
        default=None,
        description="Path to a benchmark JSON file. Unset uses the default retrieval benchmark.",
    )
    k: int = Field(default=DEFAULT_K, ge=1, description="Depth to score Recall/Precision/nDCG at.")

    @property
    def pipeline_config(self) -> dict[str, str | None]:
        """What gets recorded on the ``Experiment`` row and applied as
        ``AppSettings`` overrides when the retriever (or engine) is built.

        ``pipeline`` is included only when set, so a retrieval-only request's
        recorded config is unchanged from before this field existed.
        """
        config: dict[str, str | None] = {"retriever": self.retriever, "reranker": self.reranker}
        if self.pipeline is not None:
            config["pipeline"] = self.pipeline
        return config


class ExperimentResponse(BaseModel):
    """What was run."""

    id: uuid.UUID
    pipeline_config: dict[str, Any]
    dataset_ref: str
    created_at: datetime

    @classmethod
    def from_domain(cls, experiment: models.Experiment) -> ExperimentResponse:
        """Build from a :class:`~core.db.models.Experiment` row."""
        return cls(
            id=experiment.id,
            pipeline_config=experiment.pipeline_config,
            dataset_ref=experiment.dataset_ref,
            created_at=experiment.created_at,
        )


class EvaluationResponse(BaseModel):
    """How an experiment scored."""

    experiment_id: uuid.UUID
    metrics: dict[str, float | list[float]] = Field(
        description="Scalar metrics (recall_at_10, faithfulness_mean, ...) alongside "
        "raw per-repeat observations (faithfulness_observations, ...) for stochastic ones."
    )
    created_at: datetime

    @classmethod
    def from_domain(cls, evaluation: models.Evaluation) -> EvaluationResponse:
        """Build from a :class:`~core.db.models.Evaluation` row."""
        return cls(
            experiment_id=evaluation.experiment_id,
            metrics=evaluation.metrics,
            created_at=evaluation.created_at,
        )
