"""Structured (JSON) logging for the API process.

One log line per event, each a JSON object with a stable set of keys --
machine-parseable, and greppable/joinable by ``request_id``
(:mod:`api.middleware.request_logging`) across the concurrent requests a real
deployment actually has, unlike interleaved free-text lines.

Without this, logging in this process was unconfigured entirely: Python's
root logger defaults to ``WARNING`` with no formatter, so every ``.info()``
call already written across the codebase before this module existed --
retrieval timing in ``core/retrieval/corpus.py``, labelling progress in
``core/evaluation/labelling.py`` -- was silently dropped, not merely
unstructured.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from api.middleware.request_logging import RequestIdFilter

__all__ = ["configure_logging"]

_STANDARD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
        "request_id",
    }
)
"""Attributes every :class:`logging.LogRecord` carries regardless of caller,
plus ``request_id`` (handled separately, always first). Anything else on a
record came from a call's own ``extra=`` -- e.g. ``http_method``,
``duration_ms`` -- and is included verbatim rather than requiring each
caller to also update this module."""


class _JsonFormatter(logging.Formatter):
    """Renders one :class:`logging.LogRecord` as one JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Attach a JSON handler and the request-id filter to the root logger.

    Every existing ``logging.getLogger(__name__)`` call anywhere in the
    codebase benefits automatically, since Python loggers propagate to root
    by default -- nothing else needed to change for those calls to become
    structured and correlated.

    Idempotent: safe to call more than once (a `--reload` restart, a test
    building a second app) without stacking duplicate handlers on the root
    logger.
    """
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())
    handler.addFilter(RequestIdFilter())
    root.addHandler(handler)
