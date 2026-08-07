"""Asking a question: the one endpoint that answers rather than queues.

Synchronous(-ish) because a user waiting for an answer is the interaction, not a
background task. Streaming makes the wait legible; see
:mod:`api.services.query` for why citations arrive at the end rather than with
the text.

**The supervisor classifies but does not yet branch.** Literature review and
comparison land on Days 17-18, so a request classified as either is still
answered through the QA path and the classification is reported in the response
metadata. That is honest -- the caller gets a cited answer to what they asked --
where refusing a request the platform could partly serve is not. Classification
costs a model call, so it is opt-in.
"""

from __future__ import annotations

from fastapi import APIRouter, Query
from sse_starlette.sse import EventSourceResponse

from api.dependencies import AppSettingsDep, EngineDep
from api.schemas.query import QueryRequest, QueryResponse
from api.services.query import answer_events
from core.agents.supervisor import Supervisor
from core.engine import RAGEngine
from core.generation.answer import Answer
from core.services import AppSettings, build_heavy_provider

__all__ = ["router"]

router = APIRouter(tags=["query"])


@router.post(
    "/query",
    response_model=QueryResponse,
    summary="Ask a question over the indexed papers",
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "A cited answer, or an SSE stream when stream=true.",
        }
    },
)
def ask(
    request: QueryRequest,
    engine: EngineDep,
    app_settings: AppSettingsDep,
    classify: bool = Query(
        default=False,
        description="Route the request through the supervisor and report the detected "
        "intent in the response metadata. Costs one extra model call; off by default.",
    ),
) -> QueryResponse | EventSourceResponse:
    """Answer ``question`` against the corpus, streaming if asked to.

    Raises:
        ValueError: If the question is whitespace-only. Checked here as well as
            in the engine because ``min_length`` on the schema accepts a string
            of spaces; surfaced as a 400 by the handler.
    """
    if request.is_empty_question:
        raise ValueError("Cannot answer an empty question.")

    intent = _classify(request.question, app_settings) if classify else None

    def produce() -> Answer:
        return _run(engine, request, intent)

    if not request.stream:
        return QueryResponse.from_domain(
            produce(),
            pipeline=engine.strategy_name,
            include_chunks=request.include_chunks,
            include_trace=request.include_trace,
        )

    # The work happens inside the stream so that a failure becomes an `error`
    # event rather than escaping after the 200 has already been sent.
    return EventSourceResponse(
        answer_events(
            produce,
            pipeline=engine.strategy_name,
            include_chunks=request.include_chunks,
            include_trace=request.include_trace,
        )
    )


def _run(engine: RAGEngine, request: QueryRequest, intent: str | None) -> Answer:
    """Run the engine, recording the detected intent when there is one."""
    answer = engine.ask(
        request.question,
        document_checksums=request.document_checksums,
        sections=request.sections,
    )
    if intent is not None:
        answer.metadata["intent"] = intent
    return answer


def _classify(question: str, app_settings: AppSettings) -> str:
    """Ask the supervisor which capability this request wants.

    On the heavy tier: this is one call whose answer selects the pipeline, and a
    3B model confused ``comparison`` with ``qa`` on a quarter of a labelled set,
    which sends the whole request down the wrong path.
    """
    return Supervisor(build_heavy_provider(app_settings)).route(question).intent.value
