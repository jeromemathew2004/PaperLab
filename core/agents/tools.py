"""The agent layer's tools: deterministic, non-LLM, and thin over ``core/``.

ADR-0010 names four -- ``search_papers``, ``retrieve_chunks``, ``rerank`` and
``fetch_paper_metadata``. Two of them are here. The other two are
:meth:`~core.retrieval.base.Retriever.retrieve` and
:meth:`~core.reranking.base.Reranker.rerank` themselves, called directly by the
agent that needs them: a function that forwards its arguments to one method and
returns the result unchanged is indirection with a docstring, and the ADR's
actual requirement -- that tools are deterministic wrappers over the existing
modules rather than a parallel implementation -- is met by calling those modules,
not by renaming them. What is here is what genuinely wraps something:

* :func:`search_papers` turns a topic into a ranked list of *papers*, which the
  retrieval engine has no notion of -- it ranks chunks. The orchestrator's
  per-paper fan-out (literature review, comparison) needs that aggregation, and
  doing it over retrieval hits rather than a SQL text match keeps one definition
  of relevance in the system: the one being benchmarked.
* :func:`fetch_paper_metadata` reads a ``paper`` row and returns a frozen
  dataclass. The wrapping *is* the value: it owns the session lifetime, so an
  ORM row never escapes into an agent that would touch a detached attribute
  three nodes later.

Both take their dependency as an explicit first argument rather than living on a
tools object. An agent then holds exactly what it uses -- the retrieval agent
needs no database -- and Day 14 can hand any of them to a tool-calling model with
``StructuredTool.from_function`` and a closure, which is a line per tool.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from core.db import models
from core.db.unit_of_work import UnitOfWorkFactory
from core.parser.document import SectionKind
from core.retrieval.base import Retriever
from core.retrieval.hybrid import DEFAULT_CANDIDATE_K

__all__ = ["DEFAULT_PAPER_LIMIT", "PaperSummary", "fetch_paper_metadata", "search_papers"]

DEFAULT_PAPER_LIMIT = 5
"""Papers returned by :func:`search_papers` when a caller does not say.

Each one becomes a parallel specialist agent in the orchestrator's fan-out, so
this is a fan-out width and a share of the per-run budget, not a page size.
"""


@dataclass(frozen=True, slots=True)
class PaperSummary:
    """A paper's bibliographic record, detached from the session that read it.

    Every field is what the ``paper`` row holds, including ``None`` -- metadata
    extraction is heuristic and frequently comes up empty
    (:class:`~core.parser.document.PaperMetadata`), and an agent told a paper has
    no detectable title can say so, whereas one handed a guess cannot tell the
    guess from the truth.
    """

    checksum: str
    """SHA-256 of the source file. The corpus filter every retrieval call takes,
    which is what makes this summary usable as a fan-out key."""

    title: str | None
    authors: tuple[str, ...]
    year: int | None
    doi: str | None
    abstract: str | None
    page_count: int


def search_papers(
    retriever: Retriever,
    unit_of_work: UnitOfWorkFactory,
    query: str,
    *,
    limit: int = DEFAULT_PAPER_LIMIT,
    candidate_k: int = DEFAULT_CANDIDATE_K,
    sections: Sequence[SectionKind] | None = None,
) -> tuple[PaperSummary, ...]:
    """Return the papers most relevant to ``query``, best first.

    Relevance is decided by the configured retriever, then lifted from chunks to
    papers: a paper ranks by its single best-scoring chunk, in the order
    retrieval returned them. Ranking by best chunk rather than by hit count is
    deliberate -- counting hits rewards long papers and papers that repeat
    themselves, which is a length bias in the fan-out that nothing downstream
    would correct for.

    Args:
        retriever: Any registered retrieval strategy.
        unit_of_work: Opens the transaction the metadata is read in.
        query: The topic to search for.
        limit: Maximum papers to return.
        candidate_k: Chunks retrieved before aggregation. Deep by default,
            because the papers ranked 4th and 5th are usually represented by
            chunks well below the top ten.
        sections: Restrict to these section kinds. ``None`` searches all.

    Returns:
        At most ``limit`` summaries, best first, possibly fewer or empty. A
        paper whose vectors are indexed but whose row is missing is skipped
        rather than returned half-populated -- the fan-out would have nothing to
        cite it by.

    Raises:
        ValueError: If ``limit`` or ``candidate_k`` is less than 1. An empty
            ``query`` is rejected by the retriever, which owns that contract.
    """
    if limit < 1:
        raise ValueError(f"limit must be at least 1; got {limit}.")
    if candidate_k < 1:
        raise ValueError(f"candidate_k must be at least 1; got {candidate_k}.")

    results = retriever.retrieve(query, k=candidate_k, sections=sections)
    ranked: list[str] = []
    for result in results:
        checksum = result.chunk.document_checksum
        if checksum not in ranked:
            ranked.append(checksum)
        if len(ranked) == limit:
            break

    if not ranked:
        return ()
    with unit_of_work() as uow:
        found = (uow.papers.get_by_checksum(checksum) for checksum in ranked)
        return tuple(_summarize(paper) for paper in found if paper is not None)


def fetch_paper_metadata(unit_of_work: UnitOfWorkFactory, checksum: str) -> PaperSummary | None:
    """Return the bibliographic record for one paper, or ``None`` if unknown.

    Args:
        unit_of_work: Opens the transaction the row is read in.
        checksum: The paper's SHA-256, as carried on every retrieved chunk.

    Returns:
        The summary, or ``None`` when no paper has that checksum. Missing is a
        normal answer here: a citation can name a paper that has since been
        deleted, and an agent that gets ``None`` renders the citation without
        the title rather than failing the run.
    """
    with unit_of_work() as uow:
        paper = uow.papers.get_by_checksum(checksum)
        return None if paper is None else _summarize(paper)


def _summarize(paper: models.Paper) -> PaperSummary:
    """Copy a ``paper`` row into a frozen dataclass, inside its session."""
    return PaperSummary(
        checksum=paper.checksum,
        title=paper.title,
        authors=tuple(paper.authors),
        year=paper.year,
        doi=paper.doi,
        abstract=paper.abstract,
        page_count=paper.page_count,
    )
