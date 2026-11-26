"""Building retrieval ground truth with LLM assistance.

``PRD.md`` §8 asks for candidate queries and relevance labels generated with LLM
assistance and a sample validated by hand. This is that generator. It does three
things per query: write a question from a passage, gather candidate passages that
might also answer it, and grade each candidate.

**The candidate pool is the union of every retrieval strategy, and that is the
whole methodological point.** Labels gathered from one retriever can only ever
mark relevant what that retriever already found, so a chunk dense retrieval never
surfaces is unlabelled, and dense retrieval then scores a perfect recall against
its own blind spot. Since dense-versus-BM25-versus-hybrid *is* this project's
thesis (``PRD.md`` §5a), labelling from one of them would rig the comparison it
exists to make. Pooling every strategy at a deep k is the standard mitigation --
it is TREC pooling, and its residual bias is documented rather than denied: a
chunk that *no* strategy retrieves at depth k stays unlabelled, so absolute
recall is optimistic while the comparison between strategies is fair.

**Grading here is not the grading ADR-0011 measured.** The tiering decision put
retrieval grading on the light local tier, where a 3B model scored 3/3 on
labelled cases. This is a different task wearing the same word: inside the
retrieval loop a wrong grade costs one extra rewrite, while here it *is* the
ground truth every future score is measured against. Run against the light tier
first, the sample validated by hand was wrong on three of three queries -- the
passage stating "we set the feed-forward/filter size to be 4H, i.e., 3072 for
H = 768" graded 1 for the question asking that exact number, while a table not
mentioning it graded 2. So both writer and grader are the heavy tier. Grading
is still the larger share of the calls, which makes labelling a big corpus a
batched job rather than a free one.

**Nothing here decides the dataset is good.** Output is candidate ground truth;
a human validates a sample before it is trusted, which is why every query is
written with ``validated: false`` and
:func:`~core.evaluation.benchmark.sample_for_validation` picks the sample.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from core.chunking.chunk import Chunk
from core.evaluation.benchmark import (
    MAX_GRADE,
    BenchmarkQuery,
    CorpusPaper,
    RelevanceLabel,
    RetrievalBenchmark,
)
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider
from core.retrieval.base import Retriever

__all__ = [
    "GRADE_PROMPT_ID",
    "QUERY_PROMPT_ID",
    "GeneratedQuestion",
    "LabellingConfig",
    "PassageGrade",
    "build_benchmark",
]

logger = logging.getLogger(__name__)

QUERY_PROMPT_ID = "benchmark_query"
GRADE_PROMPT_ID = "benchmark_grade"


class GeneratedQuestion(BaseModel):
    """A candidate benchmark question.

    Field descriptions reach the model as the schema, so they are prompt text.
    """

    answerable: bool = Field(
        description=(
            "True only if the passage contains a specific, checkable fact a question can "
            "be written against. False for a passage that is boilerplate, a reference "
            "list, or too vague to test retrieval with."
        )
    )
    question: str = Field(
        default="",
        description="The question, one sentence, or empty when answerable is false.",
    )


class PassageGrade(BaseModel):
    """How relevant one passage is to one question."""

    grade: int = Field(
        ge=0,
        le=MAX_GRADE,
        description=(
            "2 if the passage directly answers the question, 1 if it is genuinely useful "
            "context for it, 0 if it does not help. 0 is the common answer."
        ),
    )


@dataclass(frozen=True, slots=True)
class LabellingConfig:
    """Knobs for a labelling run."""

    candidate_k: int = 12
    """Candidates pooled *per strategy* before grading. Deeper pools find more
    relevant chunks and cost one grading call each; twelve across three
    strategies is roughly twenty distinct candidates a query after overlap."""

    min_chunk_chars: int = 300
    """Below this a chunk is a heading, a caption fragment or a stray line, and a
    question written from it tests nothing."""

    max_queries_per_paper: int = 8
    """Keeps one long paper from dominating a small corpus, which would make the
    benchmark measure retrieval within that paper rather than across the set."""

    max_consecutive_failures: int = 5
    """How many questions in a row may fail before the run gives up.

    A labelling run is long -- a fifteen-paper corpus is hundreds of model calls
    over tens of minutes -- and a single transient connection error should not
    discard all of it. Failures are therefore skipped, not raised. But *only*
    transient ones: a backend that is genuinely down fails every call, and a run
    that ploughed on regardless would spend its whole corpus producing nothing
    and report an empty benchmark as a success.
    """


@dataclass(slots=True)
class _Progress:
    """What a run produced, for the caller to report."""

    considered: int = 0
    rejected: int = 0
    failed: int = 0
    consecutive_failures: int = 0
    queries: list[BenchmarkQuery] = field(default_factory=list)


_DESCRIPTION = (
    "Retrieval ground truth generated with LLM assistance and pooled across every "
    "retrieval strategy, then validated by hand in part. See "
    "benchmarks/retrieval/README.md."
)


def build_benchmark(
    chunks: Sequence[Chunk],
    papers: Sequence[CorpusPaper],
    retrievers: Sequence[Retriever],
    *,
    writer: LLMProvider,
    grader: LLMProvider,
    chunking: dict[str, str],
    config: LabellingConfig | None = None,
    schema_version: int = 1,
    resume: RetrievalBenchmark | None = None,
    checkpoint: Callable[[RetrievalBenchmark], None] | None = None,
) -> RetrievalBenchmark:
    """Generate candidate queries and graded labels over an indexed corpus.

    Args:
        chunks: The corpus, as stored. Questions are written from a subset.
        papers: The papers those chunks came from, for the dataset's record of
            what it was built over.
        retrievers: Every strategy to pool candidates from. Passing one is
            allowed and biases the result toward it -- see the module docstring.
        writer: Provider that writes questions.
        grader: Provider that grades candidates. Most of the calls, and the one
            that decides ground truth — see the module docstring on why it is
            not the light tier.
        chunking: The chunker configuration these chunk ids came from, recorded
            so staleness is detectable later.
        config: Limits for the run.
        schema_version: Version stamped on the produced dataset.
        resume: A previously produced benchmark to continue. Its queries are
            kept as-is -- including whatever ``validated`` they already carry --
            and their source chunks are never re-labelled, so continuing a run
            never re-pays for work already done. Must share ``chunking`` with
            this run, checked here for the same reason
            :func:`~core.evaluation.benchmark.load_benchmark` refuses a file
            that omits it: a different chunker means the same chunk id points
            at different text, and silently mixing labels from two chunkings
            would corrupt the set rather than merely miss some.

            Papers are processed **least-covered first**, ranked by ``resume``'s
            own query count per paper. A run that always started from the same
            fixed order would keep dying (rate limits) partway through the same
            early papers on every resume and never reach the rest -- observed
            live, not hypothetical: eleven of seventeen papers still had zero
            queries after eight successive resumed runs, all fixed-order. This
            is what makes an interrupted run's *coverage* improve monotonically
            with every attempt, not just its total count.
        checkpoint: Called with the benchmark accumulated so far after every
            new query, so a caller can persist it. A labelling run is hundreds
            of calls over tens of minutes against a free tier that can run out
            of quota at any point; :class:`~core.llm.fallback.FallbackProvider`
            covers *one backend* running dry mid-call, but not the whole chain
            running dry, or the process dying outright. Without this, whatever
            had been produced up to that point was simply lost, because nothing
            was written until the function returned successfully. ``resume`` is
            the other half: what a later call does with a checkpoint.

    Returns:
        A :class:`~core.evaluation.benchmark.RetrievalBenchmark`. Every newly
        produced query is ``validated=False``; a resumed query keeps whatever
        it already had. Nothing here decides the labels are good.

    Raises:
        ValueError: If ``resume`` was built from a different ``chunking``.
    """
    settings = config or LabellingConfig()
    if resume is not None and resume.chunking != chunking:
        raise ValueError(
            f"Cannot resume {len(resume.queries)} queries built from chunking "
            f"{resume.chunking}; this run is configured for {chunking}. A different "
            f"chunker means the same chunk id points at different text."
        )
    by_id = {chunk.id: chunk for chunk in chunks}
    already_labelled = (
        frozenset(query.source_chunk_id for query in resume.queries) if resume else frozenset()
    )
    progress = _Progress(queries=list(resume.queries) if resume else [])

    def snapshot() -> RetrievalBenchmark:
        return RetrievalBenchmark(
            schema_version=schema_version,
            chunking=chunking,
            papers=tuple(papers),
            queries=tuple(progress.queries),
            description=_DESCRIPTION,
        )

    coverage = Counter(query.paper_checksum for query in progress.queries)
    for paper in sorted(papers, key=lambda paper: coverage[paper.checksum]):
        candidates = _eligible(chunks, paper.checksum, settings, exclude=already_labelled)
        for chunk in candidates[: settings.max_queries_per_paper]:
            progress.considered += 1
            try:
                question = _write_question(writer, chunk)
                labels = (
                    ()
                    if question is None
                    else _label(question, chunk, by_id, retrievers, grader, settings)
                )
            except Exception as error:  # noqa: BLE001 - one blip must not lose the run
                progress.failed += 1
                progress.consecutive_failures += 1
                logger.warning(
                    "Labelling failed for chunk %s (%d in a row): %s: %s",
                    chunk.id,
                    progress.consecutive_failures,
                    type(error).__name__,
                    error,
                )
                if progress.consecutive_failures >= settings.max_consecutive_failures:
                    raise RuntimeError(
                        f"{progress.consecutive_failures} labelling failures in a row; "
                        f"the backend is not merely flaky. Produced "
                        f"{len(progress.queries)} queries before stopping."
                    ) from error
                continue
            progress.consecutive_failures = 0
            if question is None:
                progress.rejected += 1
                continue
            if not any(label.grade > 0 for label in labels):
                # The source chunk graded 0 against its own question: the question
                # drifted. Dropping it is cheaper than shipping a query whose
                # ground truth says nothing is relevant.
                progress.rejected += 1
                logger.debug("Dropped question with no relevant chunk: %s", question)
                continue
            progress.queries.append(
                BenchmarkQuery(
                    id=f"q{len(progress.queries) + 1:04d}",
                    text=question,
                    labels=labels,
                    source_chunk_id=chunk.id,
                    paper_checksum=paper.checksum,
                    validated=False,
                )
            )
            if checkpoint is not None:
                checkpoint(snapshot())

    logger.info(
        "Labelled %d queries from %d passages (%d rejected, %d failed).",
        len(progress.queries),
        progress.considered,
        progress.rejected,
        progress.failed,
    )
    return snapshot()


def _eligible(
    chunks: Sequence[Chunk],
    checksum: str,
    settings: LabellingConfig,
    *,
    exclude: frozenset[str] = frozenset(),
) -> list[Chunk]:
    """Substantive chunks of one paper, longest first, minus any already labelled.

    Longest first rather than sampled at random because length correlates with
    having a checkable fact in it, and a run capped at eight questions a paper
    should spend them on the passages most likely to yield one. ``exclude`` is
    how a resumed run avoids re-labelling (and re-paying for) a chunk a prior
    attempt already covered.
    """
    return sorted(
        (
            chunk
            for chunk in chunks
            if chunk.document_checksum == checksum
            and len(chunk.text) >= settings.min_chunk_chars
            and chunk.id not in exclude
        ),
        key=lambda chunk: len(chunk.text),
        reverse=True,
    )


def _write_question(
    provider: LLMProvider, chunk: Chunk, prompt: Prompt | None = None
) -> str | None:
    """Ask for one question this chunk answers, or ``None`` if it cannot."""
    rendered = prompt or load_prompt(QUERY_PROMPT_ID)
    generated = provider.structured(
        rendered.render(passage=chunk.text), GeneratedQuestion, system=rendered.system
    )
    if not generated.answerable or not generated.question.strip():
        return None
    return " ".join(generated.question.split())


def _label(
    question: str,
    source: Chunk,
    by_id: dict[str, Chunk],
    retrievers: Sequence[Retriever],
    grader: LLMProvider,
    settings: LabellingConfig,
) -> tuple[RelevanceLabel, ...]:
    """Pool candidates across strategies and grade each one."""
    pooled: dict[str, Chunk] = {source.id: source}
    for retriever in retrievers:
        for result in retriever.retrieve(question, k=settings.candidate_k):
            pooled.setdefault(result.chunk.id, by_id.get(result.chunk.id, result.chunk))

    prompt = load_prompt(GRADE_PROMPT_ID)
    labels = []
    for chunk_id, chunk in pooled.items():
        grade = grader.structured(
            prompt.render(question=question, passage=chunk.text),
            PassageGrade,
            system=prompt.system,
        ).grade
        if grade > 0:
            labels.append(RelevanceLabel(chunk_id=chunk_id, grade=grade))
    return tuple(sorted(labels, key=lambda label: (-label.grade, label.chunk_id)))
