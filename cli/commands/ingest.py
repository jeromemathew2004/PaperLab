"""``rag ingest`` -- run PDFs through the full ingestion path.

Delegates entirely to :class:`~core.ingestion.IngestionService`; what this module
adds is the things a *terminal* needs and a service should not know about:
discovering PDFs under a directory, reporting progress per file, and deciding
that one bad paper should not abandon the other forty.

That last choice is the substantive one. ``IngestionService.ingest`` raises on
failure, which is right for a single call. Ingesting a corpus is a batch, and a
batch that aborts on its third file leaves the operator to work out what did and
did not land. Each file is therefore caught, reported, and the run continues --
with a non-zero exit status at the end so a script still notices.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated

import typer

from cli.context import resolve_settings
from core.ingestion import IngestionResult
from core.services import build_ingestion_service

__all__ = ["ingest", "register"]


def register(app: typer.Typer) -> None:
    """Attach this command to the CLI. See ``cli/app.py``."""
    app.command("ingest")(ingest)


def discover_pdfs(path: Path) -> list[Path]:
    """Return the PDFs at ``path``: the file itself, or every PDF beneath it.

    Args:
        path: A PDF file or a directory to search recursively.

    Returns:
        Sorted paths, so a run is reproducible and its output diffable rather
        than ordered by whatever the filesystem returned.

    Raises:
        FileNotFoundError: If ``path` does not exist.
    """
    if not path.exists():
        raise FileNotFoundError(f"No such file or directory: {path}")
    if path.is_file():
        return [path]
    return sorted(p for p in path.rglob("*.pdf") if p.is_file())


def ingest(
    path: Annotated[
        Path | None,
        typer.Argument(help="A PDF, or a directory to ingest recursively. Defaults to PAPERS_DIR."),
    ] = None,
    papers_dir: Annotated[
        Path | None, typer.Option("--papers-dir", help="Override PAPERS_DIR.")
    ] = None,
    chroma_dir: Annotated[
        Path | None, typer.Option("--chroma-dir", help="Override CHROMA_DIR.")
    ] = None,
    embedding_model: Annotated[
        str | None, typer.Option("--embedding-model", help="Registered embedder to index with.")
    ] = None,
) -> None:
    """Ingest papers: parse, chunk, embed, and index them.

    Writes paper and chunk records to PostgreSQL and vectors to Chroma. Both are
    required; a paper is only marked ready once its vectors are stored, so a
    partial failure never leaves a paper listed but unsearchable.

    Re-ingesting an unchanged paper is a no-op -- papers are identified by
    content checksum, so running this over a growing directory is safe and cheap.
    """
    settings = resolve_settings(
        papers_dir=papers_dir, chroma_dir=chroma_dir, embedding_model=embedding_model
    )
    target = path if path is not None else settings.papers_dir

    try:
        pdfs = discover_pdfs(target)
    except FileNotFoundError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from error

    if not pdfs:
        typer.secho(f"No PDFs found under {target}.", fg=typer.colors.YELLOW)
        typer.echo(f"Put papers in {settings.papers_dir} or pass a path.")
        raise typer.Exit(code=1)

    typer.echo(f"Ingesting {len(pdfs)} PDF(s) from {target}")
    typer.echo(f"  index: {settings.chroma_dir}  ·  embeddings: {settings.embedding_model}\n")

    service = build_ingestion_service(settings)
    ingested: list[IngestionResult] = []
    skipped: list[IngestionResult] = []
    failed: list[tuple[Path, Exception]] = []
    started = time.perf_counter()

    for position, pdf in enumerate(pdfs, start=1):
        prefix = f"[{position}/{len(pdfs)}] {pdf.name}"
        try:
            result = service.ingest(pdf)
        except Exception as error:  # noqa: BLE001 - one bad paper must not end the batch
            failed.append((pdf, error))
            typer.secho(f"{prefix}: failed — {error}", fg=typer.colors.RED, err=True)
            continue
        if result.deduplicated:
            skipped.append(result)
            typer.secho(f"{prefix}: already indexed", fg=typer.colors.BLUE)
        else:
            ingested.append(result)
            typer.secho(f"{prefix}: {result.chunk_count} chunks", fg=typer.colors.GREEN)

    elapsed = time.perf_counter() - started
    chunks = sum(result.chunk_count for result in ingested)
    typer.echo(
        f"\n{len(ingested)} ingested ({chunks} chunks) · {len(skipped)} already indexed · "
        f"{len(failed)} failed · {elapsed:.1f}s"
    )
    if failed:
        raise typer.Exit(code=1)
