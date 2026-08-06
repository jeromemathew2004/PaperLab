"""Requesting a literature review.

Only the *request* is modelled here. The review itself comes back on the job's
``result`` envelope, whose payload is rendered by
:meth:`~core.agents.review.LiteratureReview.to_payload` in ``core`` -- a worker
writes it and the API only reads it back, so declaring a second response model
would be a second serialisation to keep in step with the first.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from core.agents.review import DEFAULT_MAX_PAPERS

__all__ = ["LiteratureReviewRequest"]

MAX_PAPERS_CEILING = 15
"""Upper bound on the papers one review may cover.

Every paper costs a retrieval agent and adds its passages to a single synthesis
prompt, so an unbounded request is a way to exhaust a worker and overflow a
context window at the same time. Fifteen is the size of the whole benchmark
corpus (``PRD.md`` §8), which makes "review everything indexed" expressible and
anything larger meaningless.
"""


class LiteratureReviewRequest(BaseModel):
    """A topic to review across the indexed corpus."""

    model_config = ConfigDict(extra="forbid")

    topic: str = Field(
        min_length=1,
        max_length=500,
        description="What the review is about, in the user's own words.",
    )
    max_papers: int | None = Field(
        default=None,
        ge=1,
        le=MAX_PAPERS_CEILING,
        description=(
            f"Papers to cover. Omitted uses the default of {DEFAULT_MAX_PAPERS}; "
            f"the ceiling is {MAX_PAPERS_CEILING}."
        ),
    )

    @property
    def is_empty_topic(self) -> bool:
        """Whether the topic is whitespace only, which ``min_length`` allows."""
        return not self.topic.strip()
