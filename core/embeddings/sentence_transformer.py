"""The one embedder implementation, parametrized per model.

Both MVP checkpoints -- ``BAAI/bge-small-en-v1.5`` (default) and
``intfloat/e5-base-v2`` (comparison) -- run through
:class:`SentenceTransformerEmbedder`. Everything that differs between them is
data, captured in an :class:`EmbeddingModelSpec`: the checkpoint id, the vector
width, and the instruction prefixes the model was trained with. The two
registered subclasses exist only to bind a spec to a config name, so that
``embedding_model: e5-base`` resolves through :mod:`core.registry` to something
constructible with no arguments.

That is the point of the comparison model: proving the seam is real costs one
spec and a three-line subclass, which is what makes the swappability claim in
``PRD.md`` §5a testable rather than aspirational.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from core.embeddings.embedder import Embedder, Vector
from core.registry import register

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

__all__ = [
    "BGE_SMALL",
    "DEFAULT_BATCH_SIZE",
    "E5_BASE",
    "BgeSmallEmbedder",
    "E5BaseEmbedder",
    "EmbeddingModelSpec",
    "SentenceTransformerEmbedder",
]

DEFAULT_BATCH_SIZE = 32
"""Passages encoded per forward pass. Sized for CPU inference on a laptop, which
is the MVP's only guaranteed hardware (ADR-0005): large enough to amortize the
per-batch overhead, small enough that peak memory stays flat on a long paper."""


@dataclass(frozen=True, slots=True)
class EmbeddingModelSpec:
    """Everything that differs between two sentence-transformers checkpoints.

    Attributes:
        name: Config-facing identifier, also used in vector-store collection
            namespaces -- keep it to characters legal there (alphanumerics,
            hyphens, underscores).
        model_id: Hugging Face checkpoint id passed to ``SentenceTransformer``.
        dimension: Vector width, declared here so the vector store can size a
            collection before any weights are loaded. Verified against the real
            model the first time it loads.
        query_prefix: Instruction prepended to queries before encoding.
        passage_prefix: Instruction prepended to indexed passages.
        max_tokens: The checkpoint's context window. Text beyond it is truncated
            by sentence-transformers rather than rejected -- recorded here so the
            chunker's size budget can be checked against it, not to gate input.
    """

    name: str
    model_id: str
    dimension: int
    query_prefix: str = ""
    passage_prefix: str = ""
    max_tokens: int = 512


BGE_SMALL = EmbeddingModelSpec(
    name="bge-small",
    model_id="BAAI/bge-small-en-v1.5",
    dimension=384,
    # BGE is asymmetric in one direction only: queries carry the retrieval
    # instruction, passages are encoded bare. Prefixing passages too would put
    # them in a different region of the space than the model was trained for.
    query_prefix="Represent this sentence for searching relevant passages: ",
    passage_prefix="",
)
"""The v1 default (``PRD.md`` §5a): 384 dimensions and ~130MB of weights, which
keeps CPU-only ingestion of a 15-paper corpus to minutes rather than hours."""

E5_BASE = EmbeddingModelSpec(
    name="e5-base",
    model_id="intfloat/e5-base-v2",
    dimension=768,
    # E5 requires both prefixes; omitting the passage one measurably degrades
    # retrieval, and the failure is silent.
    query_prefix="query: ",
    passage_prefix="passage: ",
)
"""The comparison model. Twice the width and a different prefix convention, so
an experiment that swaps it in exercises the parts of the pipeline that must not
assume a fixed dimension."""


class SentenceTransformerEmbedder(Embedder):
    """Embeds text with a local sentence-transformers checkpoint.

    Weights load on first use and are then reused for the life of the instance,
    so an embedder can be constructed in a request handler or a test without
    paying for the model.

    Vectors are always L2-normalized. This is not configurable: normalized
    vectors make cosine similarity a dot product and put every distance the
    vector store reports on the same scale, and a collection holding a mix of
    normalized and unnormalized vectors would rank incoherently with no error to
    point at.

    Args:
        spec: The checkpoint to load and the prefixes to apply.
        batch_size: Passages encoded per forward pass.
        device: Torch device string (``"cpu"``, ``"cuda"``, ``"mps"``). ``None``
            lets sentence-transformers choose the best available.

    Raises:
        ValueError: If ``batch_size`` is not positive.
    """

    def __init__(
        self,
        spec: EmbeddingModelSpec,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        device: str | None = None,
    ) -> None:
        if batch_size <= 0:
            raise ValueError(f"batch_size must be positive; got {batch_size}.")
        self.spec = spec
        self.batch_size = batch_size
        self.device = device
        self._model: SentenceTransformer | None = None
        # The API process serves requests on a thread pool. Without this, two
        # concurrent first requests would each load a full copy of the weights.
        self._load_lock = threading.Lock()

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def model_id(self) -> str:
        return self.spec.model_id

    @property
    def dimension(self) -> int:
        return self.spec.dimension

    @property
    def is_loaded(self) -> bool:
        """Whether the weights are resident. Lets callers warm the model
        deliberately (API startup) instead of paying the load inside a request."""
        return self._model is not None

    def embed_passages(self, texts: Sequence[str]) -> tuple[Vector, ...]:
        """Embed indexed text. See :meth:`Embedder.embed_passages`."""
        if not texts:
            return ()
        for position, text in enumerate(texts):
            if not text.strip():
                raise ValueError(
                    f"Cannot embed an empty passage (index {position} of {len(texts)}); "
                    f"chunking should not produce one."
                )
        return self._encode([self.spec.passage_prefix + text for text in texts])

    def embed_query(self, text: str) -> Vector:
        """Embed a search query. See :meth:`Embedder.embed_query`."""
        if not text.strip():
            raise ValueError("Cannot embed an empty query.")
        return self._encode([self.spec.query_prefix + text])[0]

    def load(self) -> None:
        """Load the weights now, so the first real call does not have to.

        Raises:
            ValueError: If the checkpoint's true width contradicts
                :attr:`EmbeddingModelSpec.dimension`. That mismatch would
                otherwise surface much later as a vector-store insert failure
                against a collection sized from the wrong number.
        """
        self._get_model()

    def _get_model(self) -> SentenceTransformer:
        """Return the loaded model, loading and validating it once."""
        with self._load_lock:
            if self._model is None:
                model = _load_sentence_transformer(self.spec.model_id, self.device)
                actual = model.get_sentence_embedding_dimension()
                if actual != self.spec.dimension:
                    raise ValueError(
                        f"Model {self.spec.model_id!r} produces {actual}-dimensional "
                        f"vectors, but {self.spec.name!r} is declared as "
                        f"{self.spec.dimension}. Fix the spec before indexing with it."
                    )
                self._model = model
            return self._model

    def _encode(self, prefixed: list[str]) -> tuple[Vector, ...]:
        """Run the forward pass and convert the result to plain float tuples."""
        raw: Any = self._get_model().encode(
            prefixed,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        rows: list[list[float]] = raw.tolist()
        return tuple(tuple(row) for row in rows)


@register("embeddings", "bge-small")
class BgeSmallEmbedder(SentenceTransformerEmbedder):
    """``BAAI/bge-small-en-v1.5`` -- the v1 default. See :data:`BGE_SMALL`."""

    def __init__(self, *, batch_size: int = DEFAULT_BATCH_SIZE, device: str | None = None) -> None:
        super().__init__(BGE_SMALL, batch_size=batch_size, device=device)


@register("embeddings", "e5-base")
class E5BaseEmbedder(SentenceTransformerEmbedder):
    """``intfloat/e5-base-v2`` -- the comparison model. See :data:`E5_BASE`."""

    def __init__(self, *, batch_size: int = DEFAULT_BATCH_SIZE, device: str | None = None) -> None:
        super().__init__(E5_BASE, batch_size=batch_size, device=device)


def _load_sentence_transformer(model_id: str, device: str | None) -> SentenceTransformer:
    """Import sentence-transformers and instantiate a checkpoint.

    Kept as a module-level function for two reasons: the import costs seconds
    and pulls in torch, so it must not happen at ``core.embeddings`` import time;
    and it is the single seam tests replace to exercise the embedder without
    downloading weights.
    """
    from sentence_transformers import SentenceTransformer

    # Annotated rather than returned directly: the library's constructor is
    # untyped, and mypy's warn_return_any rejects handing that straight back.
    model: SentenceTransformer = SentenceTransformer(model_id, device=device)
    return model
