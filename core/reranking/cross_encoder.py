"""Cross-encoder reranking, via sentence-transformers.

One class covers every cross-encoder checkpoint, because unlike the embedders
nothing varies between them but the model id -- a cross-encoder takes raw
``(query, passage)`` pairs, so there are no instruction prefixes to get right,
and it emits one score rather than a vector, so there is no width to declare or
verify. :class:`BgeRerankerV2M3` therefore binds a checkpoint to a config name
and nothing else.

The v1 default is ``BAAI/bge-reranker-v2-m3``, chosen for its Apache-2.0 licence
over the originally planned Jina reranker (CC-BY-NC-4.0, non-commercial only);
see ``docs/adr/0004-reranker-license-swap.md``.

Scoring delegates to ``CrossEncoder.rank`` rather than calling ``predict`` and
sorting here (ADR-0008): it is the library's own name for this exact operation,
and it returns ``corpus_id`` indices, which is all the wrapping this module
needs to map scores back onto the original
:class:`~core.retrieval.vector_store.base.SearchResult` objects.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from core.registry import register
from core.reranking.base import DEFAULT_TOP_N, Reranker
from core.retrieval.vector_store.base import SearchResult

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder

__all__ = [
    "BGE_RERANKER_V2_M3",
    "DEFAULT_BATCH_SIZE",
    "BgeRerankerV2M3",
    "CrossEncoderReranker",
]

BGE_RERANKER_V2_M3 = "BAAI/bge-reranker-v2-m3"
"""The v1 default checkpoint (ADR-0004). Apache-2.0, and from the same
BAAI/FlagEmbedding family as the locked embedding models, so reranking adds no
new model ecosystem to the project."""

DEFAULT_BATCH_SIZE = 16
"""Candidate pairs scored per forward pass.

Half the embedder's batch size, because a cross-encoder's input is a query *and*
a passage concatenated -- roughly twice the sequence length per row, against the
same laptop-CPU memory budget (ADR-0005).
"""


class CrossEncoderReranker(Reranker):
    """Reranks candidates with a local cross-encoder checkpoint.

    Weights load on first use and are reused for the life of the instance, so a
    reranker can be constructed in a request handler or a test without paying
    for the model.

    Args:
        model_id: Hugging Face checkpoint id, which must be a single-score
            cross-encoder (``num_labels=1``) -- a classification cross-encoder
            emits per-label logits with no ranking interpretation, and
            ``CrossEncoder.rank`` rejects it.
        batch_size: Candidate pairs scored per forward pass.
        device: Torch device string (``"cpu"``, ``"cuda"``, ``"mps"``). ``None``
            lets sentence-transformers choose the best available.

    Raises:
        ValueError: If ``model_id`` is blank or ``batch_size`` is not positive.
    """

    def __init__(
        self,
        model_id: str = BGE_RERANKER_V2_M3,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        device: str | None = None,
    ) -> None:
        if not model_id or not model_id.strip():
            raise ValueError("model_id must be a non-empty string.")
        if batch_size <= 0:
            raise ValueError(f"batch_size must be positive; got {batch_size}.")
        self.model_id = model_id
        self.batch_size = batch_size
        self.device = device
        self._model: CrossEncoder | None = None
        # The API process serves requests on a thread pool. Without this, two
        # concurrent first requests would each load a full copy of the weights.
        self._load_lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        """Whether the weights are resident. Lets callers warm the model
        deliberately (API startup) instead of paying the load inside a request."""
        return self._model is not None

    def load(self) -> None:
        """Load the weights now, so the first real call does not have to."""
        self._get_model()

    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        top_n: int = DEFAULT_TOP_N,
    ) -> tuple[SearchResult, ...]:
        """Return the ``top_n`` best-scoring candidates. See :meth:`Reranker.rerank`."""
        if not query.strip():
            raise ValueError("Cannot rerank against an empty query.")
        if top_n < 1:
            raise ValueError(f"top_n must be at least 1; got {top_n}.")
        if not results:
            # Short-circuit before touching the model: reranking nothing must not
            # cost a weight load on a request that had no candidates anyway.
            return ()

        # `rank` sorts with a stable sort, so equal scores keep the order the
        # retriever supplied -- the tie-breaking rule Reranker.rerank promises.
        ranked: list[dict[str, Any]] = self._get_model().rank(
            query,
            [result.chunk.text for result in results],
            top_k=top_n,
            batch_size=self.batch_size,
            show_progress_bar=False,
        )
        return tuple(
            SearchResult(
                chunk=results[int(item["corpus_id"])].chunk,
                # The library hands back a numpy scalar; SearchResult.score is a
                # plain float, and stays one all the way to a JSON response.
                score=float(item["score"]),
            )
            for item in ranked
        )

    def _get_model(self) -> CrossEncoder:
        """Return the loaded model, loading it once."""
        with self._load_lock:
            if self._model is None:
                self._model = _load_cross_encoder(self.model_id, self.device)
            return self._model


@register("reranking", "bge-reranker-v2-m3")
class BgeRerankerV2M3(CrossEncoderReranker):
    """``BAAI/bge-reranker-v2-m3`` -- the v1 default. See :data:`BGE_RERANKER_V2_M3`.

    Exists so ``reranker: bge-reranker-v2-m3`` resolves through
    :mod:`core.registry` to something constructible with no arguments, and so
    the config name names a checkpoint rather than a generic wrapper class.

    The name carries its version, unlike the embedders' ``bge-small``: a future
    ``jina-reranker-v2`` or ``mxbai-rerank-base-v2`` sits alongside it as a
    sibling, and the reranker line is exactly what those names distinguish.
    """

    def __init__(self, *, batch_size: int = DEFAULT_BATCH_SIZE, device: str | None = None) -> None:
        super().__init__(BGE_RERANKER_V2_M3, batch_size=batch_size, device=device)


def _load_cross_encoder(model_id: str, device: str | None) -> CrossEncoder:
    """Import sentence-transformers and instantiate a cross-encoder checkpoint.

    Kept as a module-level function for the same two reasons as its embedding
    counterpart: the import costs seconds and pulls in torch, so it must not
    happen at :mod:`core.reranking` import time; and it is the single seam tests
    replace to exercise the reranker without downloading weights.
    """
    from sentence_transformers import CrossEncoder

    # Annotated rather than returned directly: the library's constructor is
    # untyped, and mypy's warn_return_any rejects handing that straight back.
    model: CrossEncoder = CrossEncoder(model_id, device=device)
    return model
