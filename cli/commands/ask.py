"""``rag ask`` -- put a question to the indexed corpus and show the answer.

Delegates to :meth:`~core.engine.RAGEngine.ask`; everything here is
presentation. What it chooses to *show* is the point: the answer, then the
passages behind each citation, then optionally where the time went. An answer
whose citations you cannot inspect is exactly the thing this platform exists to
stop people trusting, so the sources are printed by default rather than behind a
flag.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated

import typer

from cli.context import resolve_settings
from core.generation.answer import Answer
from core.llm.base import LLMUnavailableError
from core.services import build_engine

__all__ = ["ask", "register"]

_PREVIEW_CHARS = 240
"""How much of a cited passage to show. Enough to judge whether it supports the
claim; short enough that five citations still fit on a screen."""


def register(app: typer.Typer) -> None:
    """Attach this command to the CLI. See ``cli/app.py``."""
    app.command("ask")(ask)


def ask(
    question: Annotated[str, typer.Argument(help="The question to answer.")],
    chroma_dir: Annotated[
        Path | None, typer.Option("--chroma-dir", help="Override CHROMA_DIR.")
    ] = None,
    embedding_model: Annotated[
        str | None,
        typer.Option("--embedding-model", help="Must match what the index was built with."),
    ] = None,
    reranker: Annotated[
        str | None,
        typer.Option("--reranker", help="Registered reranker. Downloads weights on first use."),
    ] = None,
    llm_model: Annotated[str | None, typer.Option("--model", help="Override LLM_MODEL.")] = None,
    pipeline: Annotated[
        str | None,
        typer.Option("--pipeline", help="'linear' (one pass) or 'agentic' (research run)."),
    ] = None,
    show_sources: Annotated[
        bool, typer.Option("--sources/--no-sources", help="Print cited passages.")
    ] = True,
    show_timing: Annotated[bool, typer.Option("--timing", help="Print elapsed time.")] = False,
    show_prompt: Annotated[
        bool, typer.Option("--show-prompt", help="Print the exact prompt sent to the model.")
    ] = False,
    show_trace: Annotated[
        bool, typer.Option("--trace", help="Print every step an agentic run took.")
    ] = False,
) -> None:
    """Ask a question against the indexed papers and print a cited answer."""
    settings = resolve_settings(
        chroma_dir=chroma_dir,
        embedding_model=embedding_model,
        reranker=reranker,
        llm_model=llm_model,
        pipeline=pipeline,
    )
    engine = build_engine(settings)

    started = time.perf_counter()
    try:
        answer = engine.ask(question)
    except LLMUnavailableError as error:
        # The provider's message already names the fix (start the daemon, pull
        # the model); repeating it as a stack trace would only bury it.
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from error
    elapsed = time.perf_counter() - started

    typer.echo(f"\n{answer.text}\n")

    if show_sources:
        _print_sources(answer)
    if show_prompt:
        typer.secho("--- prompt ---", fg=typer.colors.BRIGHT_BLACK)
        typer.echo(answer.final_prompt or "(no prompt — nothing was retrieved)")
    if show_trace:
        _print_trace(answer)
    if show_timing:
        typer.secho(
            f"{elapsed:.2f}s · {engine.strategy_name} · {len(answer.retrieved_chunks)} retrieved · "
            f"{len(answer.reranked_chunks)} in prompt · {settings.llm_model}",
            fg=typer.colors.BRIGHT_BLACK,
        )


def _print_trace(answer: Answer) -> None:
    """Show every step a multi-turn run took, in order.

    Empty for ``linear``, which needs none -- one model call means the prompt
    already is the record. This is what makes an agentic answer debuggable at
    the terminal rather than only through the API.
    """
    if not answer.trace:
        typer.secho(
            "No trace — the linear pipeline records its single prompt instead.",
            fg=typer.colors.BRIGHT_BLACK,
        )
        return

    typer.secho("Trace", fg=typer.colors.BRIGHT_BLACK)
    for event in answer.trace:
        detail = " · ".join(f"{key}={value}" for key, value in event.detail.items() if value)
        typer.secho(f"  {event.agent}/{event.step}", fg=typer.colors.CYAN, nl=not detail)
        if detail:
            typer.echo(f"  {detail}")


def _print_sources(answer: Answer) -> None:
    """Show the passage behind each citation, so a claim can be checked."""
    if not answer.citations:
        if answer.reranked_chunks:
            # Retrieval worked and the model still cited nothing: the answer may
            # be ungrounded. Worth saying plainly rather than showing an empty
            # heading the reader has to interpret.
            typer.secho(
                "No citations — this answer is not grounded in the retrieved passages.",
                fg=typer.colors.YELLOW,
            )
        return

    typer.secho("Sources", fg=typer.colors.BRIGHT_BLACK)
    for citation in answer.citations:
        chunk = citation.chunk
        typer.secho(
            f"  [{citation.marker}] page {chunk.page_number} · {chunk.section.value} "
            f"· {chunk.document_checksum[:12]}",
            fg=typer.colors.CYAN,
        )
        text = " ".join(chunk.text.split())
        if len(text) > _PREVIEW_CHARS:
            text = f"{text[:_PREVIEW_CHARS]}…"
        typer.echo(f"      {text}")
