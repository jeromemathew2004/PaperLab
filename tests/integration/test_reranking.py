"""Integration tests that load the real ``bge-reranker-v2-m3`` checkpoint.

Excluded from the default run and from CI (``pytest -m "not integration"``)
because they download ~2GB of weights on first execution. Run them
deliberately::

    uv run pytest -m integration

They exist to catch what a fake cannot: that the checkpoint is a single-score
cross-encoder at all (``CrossEncoder.rank`` refuses anything else, and the
failure would only appear at runtime), that it genuinely reorders a shortlist
the retriever got wrong -- the entire justification for spending a forward pass
per candidate -- and that its scores are reproducible, which the evaluation
harness depends on (``PRD.md`` §12).
"""

from __future__ import annotations

import pytest

from core.chunking.chunk import Chunk, make_chunk_id
from core.parser.document import SectionKind
from core.reranking import BgeRerankerV2M3
from core.retrieval.vector_store.base import SearchResult

pytestmark = pytest.mark.integration

CHECKSUM = "a" * 64

QUERY = "How do transformer models handle long-range dependencies?"
RELEVANT = (
    "Self-attention lets every token attend directly to every other token, so "
    "the path length between distant positions is constant rather than linear."
)
RELATED_BUT_OFF_TOPIC = (
    "Transformer models are trained with the Adam optimizer and a linear warmup "
    "schedule over the first ten thousand steps."
)
IRRELEVANT = "We baked the sourdough at 230 degrees for forty minutes."


def shortlist(*texts: str) -> tuple[SearchResult, ...]:
    """Build candidates in the given (deliberately wrong) retrieval order."""
    return tuple(
        SearchResult(
            chunk=Chunk(
                id=make_chunk_id(CHECKSUM, i),
                document_checksum=CHECKSUM,
                index=i,
                text=text,
                page_number=i + 1,
                section=SectionKind.METHODOLOGY,
                section_title="Methodology",
            ),
            # Descending, so any correct reordering must come from the reranker
            # rather than from the order it was handed.
            score=1.0 - i * 0.1,
        )
        for i, text in enumerate(texts)
    )


@pytest.fixture(scope="module")
def reranker() -> BgeRerankerV2M3:
    model = BgeRerankerV2M3(device="cpu")
    model.load()
    return model


class TestRealCheckpoint:
    def test_the_checkpoint_is_a_single_score_cross_encoder(
        self, reranker: BgeRerankerV2M3
    ) -> None:
        """``CrossEncoder.rank`` rejects a multi-label model outright."""
        results = reranker.rerank(QUERY, shortlist(RELEVANT, IRRELEVANT))
        assert len(results) == 2

    def test_scoring_is_deterministic(self, reranker: BgeRerankerV2M3) -> None:
        """Reproducibility is load-bearing for the evaluation harness."""
        candidates = shortlist(RELEVANT, RELATED_BUT_OFF_TOPIC, IRRELEVANT)
        first = reranker.rerank(QUERY, candidates)
        second = reranker.rerank(QUERY, candidates)
        assert [r.chunk.id for r in first] == [r.chunk.id for r in second]
        assert [r.score for r in first] == pytest.approx([r.score for r in second])

    def test_batching_does_not_change_the_result(self, reranker: BgeRerankerV2M3) -> None:
        """A candidate must score identically whether it arrived alone or in a batch."""
        alone = reranker.rerank(QUERY, shortlist(RELEVANT))[0]
        batched = next(
            r
            for r in reranker.rerank(QUERY, shortlist(IRRELEVANT, RELEVANT, RELATED_BUT_OFF_TOPIC))
            if r.chunk.text == RELEVANT
        )
        assert alone.score == pytest.approx(batched.score, abs=1e-4)


class TestRankingQuality:
    def test_rescues_a_relevant_chunk_the_retriever_ranked_last(
        self, reranker: BgeRerankerV2M3
    ) -> None:
        """The reranker's entire justification, in one assertion."""
        results = reranker.rerank(QUERY, shortlist(IRRELEVANT, RELATED_BUT_OFF_TOPIC, RELEVANT))
        assert results[0].chunk.text == RELEVANT

    def test_separates_off_topic_from_unrelated(self, reranker: BgeRerankerV2M3) -> None:
        """Same-domain-but-wrong-question is the hard case a bi-encoder blurs."""
        results = reranker.rerank(QUERY, shortlist(IRRELEVANT, RELATED_BUT_OFF_TOPIC))
        assert [r.chunk.text for r in results] == [RELATED_BUT_OFF_TOPIC, IRRELEVANT]

    def test_scores_descend(self, reranker: BgeRerankerV2M3) -> None:
        results = reranker.rerank(QUERY, shortlist(IRRELEVANT, RELEVANT, RELATED_BUT_OFF_TOPIC))
        scores = [r.score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_identical_texts_keep_their_retrieval_order(self, reranker: BgeRerankerV2M3) -> None:
        """The only way to force a real tie -- and the promise made in
        :meth:`Reranker.rerank` is that retrieval order breaks it."""
        candidates = shortlist(RELEVANT, RELEVANT)
        results = reranker.rerank(QUERY, candidates)
        assert [r.chunk.id for r in results] == [c.chunk.id for c in candidates]

    def test_truncates_a_deep_shortlist_to_the_prompt_budget(
        self, reranker: BgeRerankerV2M3
    ) -> None:
        """Retrieve deep, rerank shallow -- the shape the pipeline is built around."""
        candidates = shortlist(*([IRRELEVANT] * 20 + [RELEVANT]))
        results = reranker.rerank(QUERY, candidates, top_n=3)
        assert len(results) == 3
        assert results[0].chunk.text == RELEVANT
