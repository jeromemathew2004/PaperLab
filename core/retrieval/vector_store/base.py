"""The vector-store interface and the collection-naming rules every backend shares.

A :class:`VectorStore` holds embedded chunks and answers similarity queries. Two
design points are load-bearing rather than stylistic:

*The store owns its* :class:`~core.embeddings.embedder.Embedder`. It would be
simpler to accept precomputed vectors, but the invariant this module exists to
protect -- vectors from different embedding models are never mixed or silently
reused (``system_design_document.md`` §5 Vector Store) -- is only structural if
the store controls which model produced the vectors it holds. Owning the
embedder also gives the store the collection name and vector width it needs
before anything has been embedded.

*Filters are typed, not passthrough.* :meth:`VectorStore.search` takes
``document_checksums`` and ``sections`` rather than a backend filter dictionary.
Accepting Chroma's ``where`` dialect would leak the one implementation through
the interface meant to abstract it, and these two filters are what the product
actually needs: search within a chosen set of papers, and restrict to particular
section kinds.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from core.chunking.chunk import Chunk
from core.embeddings.embedder import Embedder, Vector
from core.parser.document import SectionKind

__all__ = [
    "DEFAULT_INDEX_VERSION",
    "LOGICAL_NAME_SEPARATOR",
    "SearchResult",
    "VectorStore",
    "logical_collection_name",
    "physical_collection_name",
]

LOGICAL_NAME_SEPARATOR = "::"
"""Separator in the logical collection name ``{embedding_model}::{version}``.

This is the contract stated in ``system_design_document.md`` §5 and surfaced in
API responses, ``IndexVersion`` rows, and logs. It is deliberately *not* what
reaches ChromaDB -- see :func:`physical_collection_name`.
"""

DEFAULT_INDEX_VERSION = "v1"
"""Index version used when a caller does not pin one.

Bumping this is how a re-chunking or prompt change that invalidates existing
vectors is rolled out without colliding with the old collection.
"""

_ILLEGAL_PHYSICAL_CHARS = re.compile(r"[^a-zA-Z0-9._-]")
_PHYSICAL_MIN_LENGTH = 3


def logical_collection_name(embedding_model: str, version: str = DEFAULT_INDEX_VERSION) -> str:
    """Return the canonical ``{embedding_model}::{version}`` namespace.

    Args:
        embedding_model: The embedder's registry name (``bge-small``), not its
            Hugging Face checkpoint id -- the short name is what configuration
            and the ``IndexVersion`` row refer to.
        version: Index version string.

    Returns:
        The logical name, e.g. ``bge-small::v1``.

    Raises:
        ValueError: If either part is empty or already contains the separator,
            which would make the name ambiguous to split back apart.
    """
    for label, part in (("embedding_model", embedding_model), ("version", version)):
        if not part or not part.strip():
            raise ValueError(f"{label} must be a non-empty string; got {part!r}.")
        if LOGICAL_NAME_SEPARATOR in part:
            raise ValueError(f"{label} must not contain {LOGICAL_NAME_SEPARATOR!r}; got {part!r}.")
    return f"{embedding_model}{LOGICAL_NAME_SEPARATOR}{version}"


def physical_collection_name(logical_name: str) -> str:
    """Map a logical collection name onto one ChromaDB will accept.

    ChromaDB restricts collection names to 3-512 characters from
    ``[a-zA-Z0-9._-]``, starting and ending alphanumeric -- so the ``::`` in the
    logical name is rejected outright. Every illegal character collapses to
    ``_``, which makes ``bge-small::v1`` into ``bge-small__v1``.

    The logical name remains the contract everywhere else and is written into the
    collection's metadata by :class:`VectorStore` implementations, so the mapping
    stays inspectable rather than being a lossy rename. Sanitizing here, rather
    than changing the separator in the design, keeps a backend's charset limits
    from dictating a cross-cutting naming contract that other backends
    (Qdrant, FAISS) would restrict differently.

    Args:
        logical_name: A name from :func:`logical_collection_name`.

    Returns:
        A ChromaDB-legal collection name.

    Raises:
        ValueError: If ``logical_name`` is empty, or contains no alphanumeric
            character to anchor the required start/end positions.
    """
    if not logical_name or not logical_name.strip():
        raise ValueError("logical_name must be a non-empty string.")
    sanitized = _ILLEGAL_PHYSICAL_CHARS.sub("_", logical_name)
    # Chroma requires alphanumeric first/last characters; "_v1" or "bge-" are
    # legal in the middle but not at the edges.
    sanitized = sanitized.strip("._-")
    if not sanitized:
        raise ValueError(
            f"logical_name {logical_name!r} has no alphanumeric characters to build a "
            f"collection name from."
        )
    if len(sanitized) < _PHYSICAL_MIN_LENGTH:
        # Pad rather than reject: a short but valid model name is a caller's
        # legitimate choice, and the logical name still disambiguates.
        sanitized = sanitized.ljust(_PHYSICAL_MIN_LENGTH, "0")
    return sanitized


@dataclass(frozen=True, slots=True)
class SearchResult:
    """One chunk returned by a similarity search, with how well it matched."""

    chunk: Chunk
    score: float
    """Relevance, higher is better. **Only comparable within one producer.**

    A vector store reports cosine similarity in ``[-1, 1]`` -- backends report
    *distance*, and implementations convert, so everything downstream can sort
    descending without knowing which store answered. A lexical retriever
    (:class:`~core.retrieval.bm25.BM25Retriever`) puts an unbounded BM25 sum
    here instead.

    Both are "higher is better", which is all a single ranking needs. Fusing two
    producers, however, cannot compare these numbers to each other -- which is
    why :class:`~core.retrieval.hybrid.HybridRetriever` fuses on rank.
    """


class VectorStore(ABC):
    """Stores embedded chunks and answers similarity queries over them.

    Implementations are constructed with the :class:`Embedder` whose vectors they
    hold; see the module docstring for why that coupling is deliberate.
    """

    @property
    @abstractmethod
    def embedder(self) -> Embedder:
        """The embedder whose vectors this collection contains."""

    @property
    @abstractmethod
    def collection_name(self) -> str:
        """The logical ``{embedding_model}::{version}`` name for this collection."""

    @abstractmethod
    def add(self, chunks: Sequence[Chunk]) -> int:
        """Embed and store ``chunks``, replacing any already stored under the same id.

        Chunk ids are deterministic (``core.chunking.chunk.make_chunk_id``), so
        re-ingesting an unchanged paper upserts rather than duplicating it. This
        is the "Update" operation in ``system_design_document.md`` §5 as well as
        the insert one -- there is no separate update path to keep in sync.

        Args:
            chunks: Chunks to index. An empty sequence is a no-op.

        Returns:
            The number of chunks written.

        Raises:
            ValueError: If two chunks in ``chunks`` share an id, which would make
                the write order decide which one survives.
        """

    @abstractmethod
    def search(
        self,
        query: str,
        k: int = 10,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Return the ``k`` chunks most similar to ``query``.

        Args:
            query: Natural-language search text, unprefixed -- the embedder
                applies whatever instruction prefix its model expects.
            k: Maximum results to return.
            document_checksums: Restrict to these papers. ``None`` -- and, for
                the same reason, an empty sequence -- searches all of them: an
                absent filter and a filter naming nothing are both "no
                restriction", and reading ``[]`` as "match nothing" would turn a
                caller's empty selection into silently empty results.
            sections: Restrict to these section kinds, with the same
                ``None``/empty handling as ``document_checksums``.

        Returns:
            Results in descending score order, at most ``k`` long and possibly
            shorter (or empty) when the collection or the filter has fewer
            matches.

        Raises:
            ValueError: If ``query`` is empty/whitespace-only or ``k`` < 1.
        """

    @abstractmethod
    def search_by_vector(
        self,
        vector: Vector,
        k: int = 10,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Search with an already-embedded query. See :meth:`search`.

        Exists so evaluation runs and hybrid retrieval can embed a query once and
        reuse the vector across several searches.

        Raises:
            ValueError: If ``vector`` length differs from the embedder's
                ``dimension``, or ``k`` < 1.
        """

    @abstractmethod
    def delete_document(self, document_checksum: str) -> int:
        """Remove every chunk belonging to one paper.

        Args:
            document_checksum: SHA-256 of the source file.

        Returns:
            The number of chunks deleted; 0 when the paper was not indexed.
        """

    @abstractmethod
    def count(self) -> int:
        """Return the number of chunks currently stored."""

    @abstractmethod
    def drop(self) -> None:
        """Delete everything in this collection.

        The store stays usable afterwards and reports :meth:`count` of 0 --
        dropping empties the collection, it does not invalidate the handle.
        Implementations that would otherwise leave a dead object must recreate
        the emptied collection rather than exposing that state to callers.

        Reindexing under a new embedding model is *not* a method here: it means
        constructing a store with the new embedder (hence a new collection name)
        and re-adding the chunks, then dropping the old collection. Keeping that
        sequence in the caller is what makes the switch explicit and reversible,
        rather than a mutation that silently discards the previous index.
        """
