"""Requesting a paper comparison.

Only the *request* is modelled here. The comparison comes back on the job's
``result`` envelope, whose payload is rendered by
:meth:`~core.agents.compare.PaperComparison.to_payload` in ``core`` -- a worker
writes it and the API only reads it back, so a second response model would be a
second serialisation to keep in step with the first.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field

from core.agents.compare import MIN_PAPERS

__all__ = ["MAX_PAPERS_CEILING", "ComparisonRequest"]

MAX_PAPERS_CEILING = 10
"""Upper bound on the papers one comparison may cover.

Lower than the literature review's fifteen, and deliberately so: every paper's
passages share a single synthesis prompt, and a comparison asks the model to
hold each paper's position on four axes at once rather than to summarise a body
of work. Ten papers side by side is already past what anyone reads.
"""


class ComparisonRequest(BaseModel):
    """The papers to compare, and optionally what to compare them on."""

    model_config = ConfigDict(extra="forbid")

    paper_ids: list[uuid.UUID] = Field(
        min_length=MIN_PAPERS,
        max_length=MAX_PAPERS_CEILING,
        description=(
            f"The papers to compare, by id, in the order they should appear. "
            f"At least {MIN_PAPERS}, at most {MAX_PAPERS_CEILING}. An id naming no "
            f"indexed paper fails the job rather than being skipped."
        ),
    )
    focus: str | None = Field(
        default=None,
        max_length=500,
        description=(
            "What to compare the papers on, in the user's own words -- 'training data', "
            "'inference cost'. Omitted compares them on methods, results and conclusions."
        ),
    )

    @property
    def distinct_paper_ids(self) -> list[uuid.UUID]:
        """The requested ids with repeats collapsed, keeping first position."""
        seen: list[uuid.UUID] = []
        for identifier in self.paper_ids:
            if identifier not in seen:
                seen.append(identifier)
        return seen

    @property
    def has_too_few_distinct_papers(self) -> bool:
        """Whether deduplication left fewer papers than a comparison needs.

        ``min_length`` counts the list, so naming one paper twice satisfies it
        while describing a comparison of a paper with itself.
        """
        return len(self.distinct_paper_ids) < MIN_PAPERS

    @property
    def has_blank_focus(self) -> bool:
        """Whether a focus was given but is whitespace only."""
        return self.focus is not None and not self.focus.strip()
