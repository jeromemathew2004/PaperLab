"""``rag worker`` -- run the process that actually ingests the uploads.

The API accepts a paper and returns a job id; nothing happens until a worker
picks it up. Making that a first-class command rather than a documented
``rq worker`` invocation means the queue name, the connection and the task
imports come from the same settings the API uses, so the two cannot be pointed
at different queues by a typo in a README.

Windows note: RQ forks by default, which Windows has no equivalent of, so the
worker runs in ``SimpleWorker`` mode there -- one job at a time, in this
process. That is a real difference (a crashing job takes the worker with it),
and it is announced at startup rather than left to be discovered.
"""

from __future__ import annotations

import os
from typing import Annotated

import typer
from rq import SimpleWorker, Worker

from core.jobs import QueueSettings, build_queue
from core.tasks import INGEST_TASK  # noqa: F401  -- imported so RQ can resolve the task

__all__ = ["register", "worker"]


def register(app: typer.Typer) -> None:
    """Attach this command to the CLI. See ``cli/app.py``."""
    app.command("worker")(worker)


def worker(
    burst: Annotated[
        bool,
        typer.Option("--burst", help="Process what is queued, then exit. Useful in CI."),
    ] = False,
) -> None:
    """Run a background worker against the project's job queue."""
    settings = QueueSettings()
    queue = build_queue(settings)

    forking = os.name != "nt"
    worker_class = Worker if forking else SimpleWorker
    if not forking:
        typer.secho(
            "Windows has no fork(): running one job at a time in this process. "
            "A job that crashes the interpreter will stop the worker.",
            fg=typer.colors.YELLOW,
        )

    typer.secho(
        f"Listening on '{settings.queue_name}' at {settings.redis_url}",
        fg=typer.colors.BRIGHT_BLACK,
    )
    try:
        worker_class([queue], connection=queue.connection).work(burst=burst)
    except KeyboardInterrupt:  # pragma: no cover - interactive
        typer.secho("Stopped.", fg=typer.colors.BRIGHT_BLACK)
