"""Request and response models -- the wire contract, separate from the domain.

The engine's own types are frozen dataclasses (ADR-0007): they are internal
pipeline objects, tuned for what the pipeline needs. These are Pydantic models
tuned for what a client needs, and the translation between them lives in each
schema's ``from_domain`` constructor.

Keeping the two apart is what stops the wire format pinning internal
refactoring: renaming a dataclass field becomes a one-line change in a
``from_domain`` rather than a breaking API change, and adding a field to an
internal type does not silently publish it.
"""

from api.schemas.common import ErrorBody, ErrorEnvelope, Page
from api.schemas.evaluate import ClaimResponse, EvaluateRequest, EvaluateResponse
from api.schemas.experiments import EvaluationResponse, ExperimentResponse, ExperimentRunRequest
from api.schemas.jobs import JobResponse
from api.schemas.papers import (
    ChunkResponse,
    PaperResponse,
    PaperSummaryResponse,
    ReindexRequest,
    UploadResponse,
)
from api.schemas.query import CitationResponse, QueryRequest, QueryResponse, TraceEventResponse
from api.schemas.review import LiteratureReviewRequest

__all__ = [
    "ChunkResponse",
    "CitationResponse",
    "ClaimResponse",
    "ErrorBody",
    "ErrorEnvelope",
    "EvaluateRequest",
    "EvaluateResponse",
    "EvaluationResponse",
    "ExperimentResponse",
    "ExperimentRunRequest",
    "JobResponse",
    "LiteratureReviewRequest",
    "Page",
    "PaperResponse",
    "PaperSummaryResponse",
    "QueryRequest",
    "QueryResponse",
    "ReindexRequest",
    "TraceEventResponse",
    "UploadResponse",
]
