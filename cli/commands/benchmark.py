"""``rag benchmark`` -- build and score the platform's benchmark datasets.

Five commands, two datasets:

* ``metadata`` scores bibliographic extraction against transcribed ground truth.
  The same scoring the test gate runs, surfaced for a human: the gate answers
  "did anything regress", this answers "where does extraction stand, and on which
  paper is it wrong". Needs no database, model or network.
* ``generate`` builds retrieval ground truth over the indexed corpus with LLM
  assistance. Needs PostgreSQL and a model.
* ``inspect`` summarises a labelled set and names the queries a human should
  validate before it is trusted.
* ``evaluate`` scores one or more retrieval strategies against that ground
  truth -- Recall@K, Precision@K, MRR, nDCG@K (``PRD.md`` §12). Needs
  PostgreSQL; ``bm25``/``hybrid`` additionally hold the corpus in process
  memory (see :mod:`core.retrieval.corpus`).
* ``export-corpus`` writes the indexed corpus to a self-contained fixture so
  :mod:`core.evaluation.regression_gate` can score retrieval in CI without a
  database or the (git-ignored) source PDFs. Needs PostgreSQL.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from cli.context import resolve_settings
from core.chunking.recursive import RecursiveChunker
from core.db.models import PaperStatus
from core.evaluation.benchmark import DEFAULT_DATASET as RETRIEVAL_DATASET
from core.evaluation.benchmark import (
    MIN_VALIDATED_FRACTION,
    CorpusPaper,
    load_benchmark,
    sample_for_validation,
    write_benchmark,
)
from core.evaluation.labelling import LabellingConfig, build_benchmark
from core.evaluation.metadata import MetadataCase, load_dataset, score_case, score_dataset
from core.evaluation.metrics import DEFAULT_K
from core.evaluation.metrics import evaluate as evaluate_retriever
from core.evaluation.regression_gate import DEFAULT_CORPUS_FIXTURE, write_corpus_fixture
from core.registry import available
from core.retrieval.base import Retriever
from core.services import (
    AppSettings,
    build_heavy_provider,
    build_retriever,
    unit_of_work,
)

__all__ = ["evaluate", "export_corpus", "generate", "inspect", "metadata", "register"]

_DEFAULTS = LabellingConfig()
"""Defaults read from the config object rather than restated, so the CLI cannot
drift from the labelling module it drives."""

_PAPER_LIMIT = 200
"""Papers pulled for a labelling run. Above this the corpus is past what the v1
benchmark targets (``PRD.md`` §8) and the run should be scoped deliberately."""

_PASSAGE_PREVIEW_CHARS = 400
"""Of a graded passage, under ``inspect --text``. Enough to judge a grade on;
short enough that a query's ten candidates stay on one screen."""

_FAILING_DETAIL_LIMIT = 10
"""Cases detailed under --verbose. A corpus of a hundred papers with everything
failing is a broken extractor, not a report worth scrolling."""


def register(app: typer.Typer) -> None:
    """Attach this command group to the CLI. See ``cli/app.py``."""
    group = typer.Typer(help="Score the platform against its benchmark datasets.")
    group.command("metadata")(metadata)
    group.command("generate")(generate)
    group.command("inspect")(inspect)
    group.command("evaluate")(evaluate)
    group.command("export-corpus")(export_corpus)
    app.add_typer(group, name="benchmark")


def generate(
    out: Annotated[
        Path, typer.Option("--out", help="Where to write the labelled set.")
    ] = RETRIEVAL_DATASET,
    per_paper: Annotated[
        int, typer.Option("--per-paper", help="Maximum queries generated per paper.")
    ] = _DEFAULTS.max_queries_per_paper,
    candidate_k: Annotated[
        int, typer.Option("--candidate-k", help="Candidates pooled per retrieval strategy.")
    ] = _DEFAULTS.candidate_k,
) -> None:
    """Generate retrieval ground truth over the indexed corpus.

    Writes candidate labels; a human validates a sample before the set is
    treated as ground truth (``PRD.md`` §8) — run ``rag benchmark inspect`` to
    see which queries that sample is.

    Checkpointed after every query and resumable: if ``--out`` already holds a
    benchmark built from the same chunking, this continues it instead of
    starting over, and a chunk that already has a label is never re-labelled or
    re-paid for. That is what makes a quota wall mid-run recoverable — rerun the
    same command, against the same backend or a different one, and it picks up
    where the last attempt stopped. Point ``--out`` elsewhere for a deliberate
    from-scratch run.

    Needs PostgreSQL and a reachable model. Both writing and grading go to the
    heavy provider: grading here decides ground truth, and the light tier was
    measured getting it wrong (see :mod:`core.evaluation.labelling`). Grading is
    most of the calls, so a large corpus can exhaust a free tier's daily quota —
    label in batches rather than downgrading the grader.

    Raises:
        typer.Exit: With code 1 if the corpus is empty, or if ``--out`` exists
            but was built from a different chunking and cannot be resumed.
    """
    settings = resolve_settings()
    with unit_of_work()() as uow:
        chunks = uow.chunks.list_corpus()
        papers = [
            CorpusPaper(
                checksum=paper.checksum,
                title=paper.title,
                chunk_count=uow.chunks.count_for_paper(paper.id),
            )
            for paper in uow.papers.list(limit=_PAPER_LIMIT)
            if paper.status is PaperStatus.READY
        ]
    if not chunks or not papers:
        typer.echo("No indexed papers. Ingest something before labelling.", err=True)
        raise typer.Exit(code=1)

    chunking = _chunking_fingerprint()
    resume = None
    if out.exists():
        resume = load_benchmark(out)
        if resume.chunking != chunking:
            typer.echo(
                f"{out} was built from chunking {resume.chunking}, but this run is "
                f"configured for {chunking}. A different chunker means the same chunk "
                f"id points at different text -- point --out elsewhere for a fresh run.",
                err=True,
            )
            raise typer.Exit(code=1)
        typer.echo(f"Resuming {out}: {resume.summary()}")

    heavy = build_heavy_provider(settings)
    typer.echo(
        f"Labelling {len(papers)} paper(s), {len(chunks)} chunks, on {heavy.name}/{heavy.model_id}."
    )
    try:
        benchmark = build_benchmark(
            chunks,
            papers,
            _every_strategy(settings),
            writer=heavy,
            grader=heavy,
            chunking=chunking,
            config=LabellingConfig(candidate_k=candidate_k, max_queries_per_paper=per_paper),
            resume=resume,
            checkpoint=lambda partial: write_benchmark(partial, out),
        )
    except RuntimeError as error:
        typer.echo(
            f"{error} Progress up to that point is already saved in {out} — "
            f"rerun this command to continue.",
            err=True,
        )
        raise typer.Exit(code=1) from error

    write_benchmark(benchmark, out)
    typer.echo(f"Wrote {out}: {benchmark.summary()}")
    typer.echo(
        f"{benchmark.validated_fraction:.0%} validated. Validate at least "
        f"{MIN_VALIDATED_FRACTION:.0%} before trusting the set."
    )


def evaluate(
    dataset: Annotated[
        Path | None, typer.Option("--dataset", help="Override the default labelled set.")
    ] = None,
    k: Annotated[
        int, typer.Option("--k", help="Depth to score Recall/Precision/nDCG at.")
    ] = DEFAULT_K,
    strategy: Annotated[
        list[str] | None,
        typer.Option(
            "--strategy",
            help="Retrieval strategy to score. Repeatable; every registered one by default.",
        ),
    ] = None,
) -> None:
    """Score retrieval strategies against labelled ground truth.

    Recall@K, Precision@K, MRR and nDCG@K (``PRD.md`` §12) for one strategy or
    every registered one, so dense-vs-BM25-vs-hybrid -- this project's central
    experiment (``PRD.md`` §5a) -- is one command rather than three.

    Needs PostgreSQL. ``bm25`` and ``hybrid`` additionally hold the chunk
    corpus in this process's memory and pay one O(corpus) rebuild on first use
    (see :mod:`core.retrieval.corpus`).
    """
    benchmark = load_benchmark(dataset)
    settings = resolve_settings()

    with unit_of_work()() as uow:
        indexed = {chunk.id for chunk in uow.chunks.list_corpus()}
    missing = benchmark.missing_chunk_ids(indexed)
    if missing:
        typer.echo(
            f"Warning: {len(missing)} labelled chunk(s) are not in the current corpus. "
            f"Every strategy's score is silently lower for it, which reads as retrieval "
            f"having gotten worse rather than as the dataset being stale.",
            err=True,
        )

    for name in strategy or available("retrieval"):
        retriever = build_retriever(settings.model_copy(update={"retriever": name}))
        typer.echo(evaluate_retriever(retriever, benchmark, strategy=name, k=k).render())
        typer.echo("")


def export_corpus(
    dataset: Annotated[
        Path | None, typer.Option("--dataset", help="Override the default labelled set.")
    ] = None,
    out: Annotated[
        Path, typer.Option("--out", help="Where to write the corpus fixture.")
    ] = DEFAULT_CORPUS_FIXTURE,
) -> None:
    """Export the indexed corpus as a self-contained fixture for the CI regression gate.

    The gate (:mod:`core.evaluation.regression_gate`) runs offline -- no
    PostgreSQL, no PDFs, since ``datasets/papers/*`` is git-ignored -- so it
    needs the corpus's chunk text checked in rather than looked up live. Re-run
    this whenever ``--dataset`` grows to cover a paper the fixture does not yet
    have, or the corpus is re-ingested; a stale fixture fails the gate loudly
    (a labelled chunk id it cannot find) rather than scoring silently wrong.

    Needs PostgreSQL.
    """
    benchmark = load_benchmark(dataset)
    with unit_of_work()() as uow:
        chunks = uow.chunks.list_corpus()
    missing = benchmark.missing_chunk_ids(chunk.id for chunk in chunks)
    if missing:
        typer.echo(
            f"Warning: {len(missing)} labelled chunk(s) are not in the current corpus.",
            err=True,
        )
    write_corpus_fixture(chunks, out)
    typer.echo(f"Wrote {out}: {len(chunks)} chunks.")


def inspect(
    dataset: Annotated[
        Path | None, typer.Option("--dataset", help="Override the default labelled set.")
    ] = None,
    sample: Annotated[
        bool, typer.Option("--sample", help="Show only the queries chosen for validation.")
    ] = False,
    text: Annotated[
        bool, typer.Option("--text", help="Print each graded passage. Needs PostgreSQL.")
    ] = False,
) -> None:
    """Summarise a labelled set, and show the queries a human should check.

    Validation means judging whether a grade is right, which cannot be done from
    a chunk id — pass ``--text`` to print the passage under each label, at the
    cost of needing the corpus in the database.
    """
    benchmark = load_benchmark(dataset)
    typer.echo(benchmark.summary())
    typer.echo("")

    passages: dict[str, str] = {}
    if text:
        with unit_of_work()() as uow:
            passages = {chunk.id: chunk.text for chunk in uow.chunks.list_corpus()}

    queries = sample_for_validation(benchmark.queries) if sample else benchmark.queries
    for query in queries:
        mark = "validated" if query.validated else "unvalidated"
        typer.echo(f"{query.id}  [{mark}]  {query.text}")
        for label in query.labels:
            typer.echo(f"    grade {label.grade}  {label.chunk_id}")
            if text:
                body = passages.get(label.chunk_id, "<not in the corpus>")
                typer.echo(f"      {' '.join(body.split())[:_PASSAGE_PREVIEW_CHARS]}")


def _every_strategy(settings: AppSettings) -> list[Retriever]:
    """One retriever per registered strategy.

    Pooling candidates across all of them is what keeps the labels from being
    biased toward whichever strategy produced them — see
    :mod:`core.evaluation.labelling`.
    """
    return [
        build_retriever(settings.model_copy(update={"retriever": name}))
        for name in available("retrieval")
    ]


def _chunking_fingerprint() -> dict[str, str]:
    """What the chunk ids were produced by, recorded for staleness detection."""
    chunker = RecursiveChunker()
    return {
        "strategy": "recursive",
        "chunk_size": str(chunker.chunk_size),
        "chunk_overlap": str(chunker.chunk_overlap),
    }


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
