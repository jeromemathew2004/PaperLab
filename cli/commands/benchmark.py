"""``rag benchmark metadata`` -- score bibliographic extraction and print the report.

The same scoring the test-suite gate runs, surfaced for a human. The gate answers
"did anything regress"; this answers "where does extraction stand, and on which
paper is it wrong", which is the question you have while improving the parser.

Needs no database, no model and no network: the dataset carries the inputs
extraction consumes, so this runs on a fresh checkout.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from core.evaluation.metadata import MetadataCase, load_dataset, score_case, score_dataset

__all__ = ["metadata", "register"]

_FAILING_DETAIL_LIMIT = 10
"""Cases detailed under --verbose. A corpus of a hundred papers with everything
failing is a broken extractor, not a report worth scrolling."""


def register(app: typer.Typer) -> None:
    """Attach this command group to the CLI. See ``cli/app.py``."""
    group = typer.Typer(help="Score the platform against its benchmark datasets.")
    group.command("metadata")(metadata)
    app.add_typer(group, name="benchmark")


def metadata(
    dataset: Annotated[
        Path | None,
        typer.Option("--dataset", help="Override the default benchmark dataset."),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Show expected against extracted for failing cases."),
    ] = False,
) -> None:
    """Score metadata extraction against transcribed ground truth.

    Raises:
        typer.Exit: With code 1 if any case scores below a perfect match, so the
            command is usable as a check and not only as a display.
    """
    cases = load_dataset(dataset)
    report = score_dataset(cases)
    typer.echo(report.render())

    failing = {case_id for entry in report.scores for case_id in entry.failures}
    if not failing:
        return

    if verbose:
        typer.echo("")
        detailed = [case for case in cases if case.id in failing][:_FAILING_DETAIL_LIMIT]
        for case in detailed:
            _describe(case)
    raise typer.Exit(code=1)


def _describe(case: MetadataCase) -> None:
    """Print expected against extracted for one case, field by field."""
    extracted = case.extracted()
    typer.echo(f"{case.id}")
    if case.notes:
        typer.echo(f"  notes: {case.notes}")
    scored = score_case(case)
    for field, actual in (
        ("title", extracted.title),
        ("authors", list(extracted.authors)),
        ("venue", extracted.venue),
        ("year", extracted.year),
    ):
        metric = "author_f1" if field == "authors" else field
        if scored[metric] >= 1.0:
            continue
        typer.echo(f"  {field}:")
        typer.echo(f"    expected: {case.expected.get(field)!r}")
        typer.echo(f"    got:      {actual!r}")
