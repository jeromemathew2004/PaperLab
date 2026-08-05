"""The embedding interface every retrieval path depends on.

An :class:`Embedder` turns text into a dense vector. Two things about this
interface are load-bearing rather than stylistic:

*Queries and passages are embedded by different methods.* Both MVP models are
asymmetric -- they were trained with an instruction prefix that differs between
the thing being searched for and the thing being searched over -- and applying
the wrong one silently degrades recall without raising anything. Splitting the
methods makes the caller state which side it is on.

*The unit is a string, not a* :class:`~core.chunking.chunk.Chunk`. Embedding has
no interest in page numbers or section titles, and queries are not chunks; the
ingestion pipeline passes ``chunk.text`` and keeps the provenance itself. The
same interface therefore serves indexing, search, and evaluation without one of
them having to fabricate a chunk to satisfy the signature.

The methods are named *passage*/*query* rather than LangChain's
*document*/*query* because ``Document`` already names a parsed PDF here
(:class:`core.parser.document.Document`), and a passage is one chunk of one.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

__all__ = ["Embedder", "Vector"]

Vector = tuple[float, ...]
"""A single dense embedding.

A tuple rather than a list or an ndarray: vectors travel alongside frozen
dataclasses through the pipeline and are never mutated in place, and the
concrete element type keeps them comparable in tests. Nothing in this project
does vector arithmetic in Python -- similarity search happens inside the vector
store -- so there is no numpy round-trip to save.
"""


class Embedder(ABC):
    """Encodes text as dense vectors for storage and similarity search.

    Implementations are expected to be cheap to construct: model weights load on
    first use, not in ``__init__``. The API process, the RQ worker, and the test
    suite all instantiate embedders they may never call, and a constructor that
    downloads several hundred megabytes would make that unaffordable.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """The registry name this embedder is configured by (e.g. ``bge-small``).

        Short and restricted to characters that are legal in a vector-store
        collection name, because it is half of the ``{embedding_model}::{version}``
        namespace that keeps one model's vectors out of another's.
        """

    @property
    @abstractmethod
    def model_id(self) -> str:
        """The fully qualified checkpoint identifier (e.g. ``BAAI/bge-small-en-v1.5``).

        Recorded on the ``IndexVersion`` row so a collection can always be traced
        back to the exact weights that produced it.
        """

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Length of every vector this embedder produces.

        Available without loading the model, since the vector store needs it to
        create a collection before anything has been embedded.
        """

    @abstractmethod
    def embed_passages(self, texts: Sequence[str]) -> tuple[Vector, ...]:
        """Embed text that is being indexed and later searched over.

        Args:
            texts: Passage texts, typically ``chunk.text`` values.

        Returns:
            One vector per input, in the same order. An empty input yields an
            empty tuple without loading the model.

        Raises:
            ValueError: If any text is empty or whitespace-only. An empty string
                embeds to a meaningless vector that still matches queries, so it
                is treated as a caller bug rather than passed through.
        """

    @abstractmethod
    def embed_query(self, text: str) -> Vector:
        """Embed a search query.

        Args:
            text: The user's question, unprefixed -- the embedder applies
                whatever instruction prefix its model expects.

        Returns:
            A single vector, directly comparable against
            :meth:`embed_passages` output from the same embedder.

        Raises:
            ValueError: If ``text`` is empty or whitespace-only.
        """
