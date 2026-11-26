"""Framing an answer as server-sent events.

**Why streaming exists here at all:** a local 3B model takes tens of seconds to
write a paragraph, and a request that returns nothing for that long is
indistinguishable from one that has hung. Streaming turns the wait into
progress.

**Three event types, not one.** ``token`` carries text as it arrives; ``done``
carries the citations, the metadata and the trace once the text is complete;
``error`` carries a failure that happened *after* the response started, when the
status code has already been sent as 200 and cannot be corrected. Without a
distinct terminal event a client cannot tell "finished" from "the connection
dropped mid-answer", which for a cited answer is the difference between showing
references and silently omitting them.

**Citations cannot stream.** A marker resolves against the passage list only
once written, and a partial answer's citations are a subset that would have to
be retracted. So they arrive whole, in ``done``.

**The engine is called once, not twice.** Streaming re-runs retrieval only if
asked to; here the answer is produced normally and its text is emitted in
slices. That keeps a streamed answer and a non-streamed one *identical* -- the
same passages, the same prompt, the same text -- which is what stops the
evaluation harness measuring one thing while users receive another. Token-level
streaming from the provider is a Phase 6 change to
:meth:`~core.llm.base.LLMProvider.stream`, and it belongs in the pipeline rather
than here.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Callable

from api.schemas.query import QueryResponse
from core.generation.answer import Answer
from core.llm.base import LLMUnavailableError

__all__ = ["CHUNK_CHARS", "answer_events"]

CHUNK_CHARS = 24
"""Characters per ``token`` event.

Not real tokens -- see the module docstring -- and sized so a paragraph arrives
in a readable stream rather than in one lump or in hundreds of near-empty
frames.
"""

logger = logging.getLogger(__name__)


async def answer_events(
    produce: Callable[[], Answer],
    *,
    pipeline: str,
    include_chunks: bool = False,
    include_trace: bool = False,
) -> AsyncIterator[dict[str, str]]:
    """Yield the SSE events for one answer.

    Args:
        produce: Runs the pipeline. A callable rather than an ``Answer`` so the
            work happens inside the stream, where a failure can be reported as
            an ``error`` event rather than escaping before the response begins.
        pipeline: Which strategy answered, for the terminal payload.
        include_chunks: Include retrieved passages in ``done``.
        include_trace: Include the agent trace in ``done``.

    Yields:
        ``sse-starlette`` event dictionaries: repeated ``token`` events, then
        exactly one ``done`` or one ``error``.
    """
    try:
        answer = produce()
    except LLMUnavailableError as error:
        yield _error_event("llm_unavailable", str(error))
        return
    except ValueError as error:
        yield _error_event("bad_request", str(error))
        return
    except Exception:
        logger.exception("Streaming query failed")
        yield _error_event("internal_error", "The server failed to answer the question.")
        return

    for start in range(0, len(answer.text), CHUNK_CHARS):
        yield {"event": "token", "data": answer.text[start : start + CHUNK_CHARS]}

    payload = QueryResponse.from_domain(
        answer,
        pipeline=pipeline,
        include_chunks=include_chunks,
        include_trace=include_trace,
    )
    yield {"event": "done", "data": payload.model_dump_json()}


def _error_event(code: str, message: str) -> dict[str, str]:
    """An error the client can read with the same shape as a normal envelope."""
    return {
        "event": "error",
        "data": json.dumps({"error": {"code": code, "message": message, "details": None}}),
    }
