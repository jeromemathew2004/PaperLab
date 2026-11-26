"""Ad-hoc evaluation of a single question, outside any experiment.

``system_design_document.md`` §7 marks this "debugging only" and does not mark
it ``202`` the way ``POST /v1/experiments/run`` is -- so, like ``/v1/query``
and for the same reason (``api/routers/query.py``), this is synchronous: a
caller waiting for a score is the interaction, not a background task, and this
scores exactly one question rather than a whole benchmark.
"""

from __future__ import annotations

from fastapi import APIRouter

from api.dependencies import EngineDep, JudgeDep
from api.schemas.evaluate import EvaluateRequest, EvaluateResponse
from core.evaluation.generation import score_faithfulness, score_relevance

__all__ = ["router"]

router = APIRouter(tags=["evaluate"])


@router.post(
    "/evaluate",
    response_model=EvaluateResponse,
    summary="Score one question/answer pair for Faithfulness and Answer Relevance",
)
def evaluate(
    request: EvaluateRequest,
    engine: EngineDep,
    judge: JudgeDep,
) -> EvaluateResponse:
    """Answer ``question`` and score the answer, outside any experiment.

    Debugging-only (``system_design_document.md`` §7): the normal path is
    ``GET /v1/experiments/{id}/evaluation``, once experiments exist. This
    scores exactly one question and persists nothing.

    The judge is always the heavy tier (:func:`~api.dependencies.get_judge`) --
    confirmed live that the light tier is unreliable at Faithfulness judging
    specifically (:mod:`core.evaluation.generation`).

    Raises:
        ValueError: If the question is whitespace-only. Checked here as well as
            in the engine because ``min_length`` on the schema accepts a string
            of spaces; surfaced as a 400 by the handler.
    """
    if request.is_empty_question:
        raise ValueError("Cannot evaluate an empty question.")

    answer = engine.ask(
        request.question,
        document_checksums=request.document_checksums,
        sections=request.sections,
    )
    faithfulness = score_faithfulness(answer, judge)
    relevance = score_relevance(answer, judge)
    return EvaluateResponse.from_domain(answer, faithfulness=faithfulness, relevance=relevance)
