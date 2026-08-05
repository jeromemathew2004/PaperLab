"""ChromaDB vector store -- the only backend built for v1.

Wraps ``langchain-chroma`` rather than driving ``chromadb`` directly, per
``docs/adr/0003-langchain-scope.md`` and the library-first default in
``docs/adr/0008-library-first-implementation.md``. LangChain handles collection
lifecycle, batching, and the query round-trip; what this module adds is the
project's own contract on top:

* the ``{embedding_model}::{version}`` namespace, sanitized into a name Chroma
  accepts (:func:`~core.retrieval.vector_store.base.physical_collection_name`),
* chunk provenance carried as metadata so a hit can be turned back into a
  citation without a Postgres round-trip,
* distances converted to similarity scores, so retrievers sort descending
  regardless of backend.

Cosine space is set explicitly at collection creation. Both MVP embedders force
L2 normalization, so cosine is the metric the vectors are built for; leaving
Chroma on its L2 default would rank correctly but report distances on a scale
nothing else in the pipeline expects.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from core.chunking.chunk import Chunk
from core.embeddings.embedder import Embedder, Vector
from core.parser.document import SectionKind
from core.registry import register
from core.retrieval.vector_store.base import (
    DEFAULT_INDEX_VERSION,
    SearchResult,
    VectorStore,
    logical_collection_name,
    physical_collection_name,
)

__all__ = ["ChromaVectorStore"]

_LOGICAL_NAME_METADATA_KEY = "logical_collection_name"
"""Where the unsanitized ``{model}::{version}`` name is recorded, so the mapping
from logical to physical name stays inspectable from the collection itself."""


class _EmbedderAdapter(Embeddings):
    """Presents this project's :class:`Embedder` as a LangChain ``Embeddings``.

    LangChain's vector stores embed through their own interface, and this
    project's :class:`Embedder` deliberately splits ``embed_passages`` from
    ``embed_query`` (the MVP models are asymmetric). The adapter is the seam
    between the two, and it is the reason the asymmetry survives the round trip
    -- ``embed_documents`` maps to the *passage* side, never the query side.
    """

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed indexed text using the model's passage prefix."""
        return [list(vector) for vector in self._embedder.embed_passages(texts)]

    def embed_query(self, text: str) -> list[float]:
        """Embed search text using the model's query prefix."""
        return list(self._embedder.embed_query(text))


@register("vector_store", "chromadb")
class ChromaVectorStore(VectorStore):
    """ChromaDB-backed vector store, namespaced per embedding model and version.

    Args:
        embedder: The embedder whose vectors this collection holds. Its
            ``name`` and the ``version`` form the collection namespace, so one
            model's vectors can never land in another's collection.
        version: Index version, bumped when a change invalidates existing
            vectors without changing the embedding model.
        persist_directory: On-disk location. ``None`` keeps the collection in
            memory -- but note that Chroma's in-memory backend is
            *process-global*: every client constructed with default settings
            shares one database, so two in-memory stores do **not** get
            independent storage. Pass distinct directories when isolation
            matters (the test suite gives each test its own).
    """

    def __init__(
        self,
        embedder: Embedder,
        *,
        version: str = DEFAULT_INDEX_VERSION,
        persist_directory: str | None = None,
    ) -> None:
        self._embedder = embedder
        self._logical_name = logical_collection_name(embedder.name, version)
        self._store = Chroma(
            collection_name=physical_collection_name(self._logical_name),
            embedding_function=_EmbedderAdapter(embedder),
            persist_directory=persist_directory,
            collection_metadata={
                # Both MVP embedders L2-normalize, so cosine is the metric the
                # vectors were built for.
                "hnsw:space": "cosine",
                _LOGICAL_NAME_METADATA_KEY: self._logical_name,
            },
        )

    @property
    def embedder(self) -> Embedder:
        """The embedder whose vectors this collection contains."""
        return self._embedder

    @property
    def collection_name(self) -> str:
        """The logical ``{embedding_model}::{version}`` name for this collection."""
        return self._logical_name

    def add(self, chunks: Sequence[Chunk]) -> int:
        """Embed and store ``chunks``. See :meth:`VectorStore.add`."""
        if not chunks:
            return 0
        ids = [chunk.id for chunk in chunks]
        duplicates = {id_ for id_, n in Counter(ids).items() if n > 1}
        if duplicates:
            raise ValueError(
                f"Duplicate chunk ids in one add() call: {sorted(duplicates)}. "
                f"Write order would decide which survives."
            )
        self._store.add_texts(
            texts=[chunk.text for chunk in chunks],
            metadatas=[_to_metadata(chunk) for chunk in chunks],
            ids=ids,
        )
        return len(chunks)

    def search(
        self,
        query: str,
        k: int = 10,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Return the ``k`` chunks most similar to ``query``. See :meth:`VectorStore.search`."""
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string.")
        return self.search_by_vector(
            self._embedder.embed_query(query),
            k,
            document_checksums=document_checksums,
            sections=sections,
        )

    def search_by_vector(
        self,
        vector: Vector,
        k: int = 10,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Search with an already-embedded query. See :meth:`VectorStore.search_by_vector`."""
        if k < 1:
            raise ValueError(f"k must be at least 1; got {k}.")
        if len(vector) != self._embedder.dimension:
            raise ValueError(
                f"Query vector has {len(vector)} dimensions but embedder "
                f"{self._embedder.name!r} produces {self._embedder.dimension}."
            )
        hits = self._store.similarity_search_by_vector_with_relevance_scores(
            embedding=list(vector),
            k=k,
            filter=_build_filter(document_checksums, sections),
        )
        return tuple(
            SearchResult(chunk=_from_document(document), score=1.0 - distance)
            for document, distance in hits
        )

    def delete_document(self, document_checksum: str) -> int:
        """Remove every chunk of one paper. See :meth:`VectorStore.delete_document`."""
        stored = self._store.get(where={"document_checksum": document_checksum}, include=[])
        ids = stored["ids"]
        if not ids:
            return 0
        self._store.delete(ids=ids)
        return len(ids)

    def count(self) -> int:
        """Return the number of chunks currently stored."""
        # include=[] fetches ids only -- no documents, metadata, or vectors.
        return len(self._store.get(include=[])["ids"])

    def drop(self) -> None:
        """Delete the collection's contents. See :meth:`VectorStore.drop`.

        Uses ``reset_collection`` rather than ``delete_collection``: the latter
        leaves LangChain holding a ``None`` collection, so every later call --
        including a harmless ``count()`` -- raises "collection not initialized".
        Deleting and recreating keeps the store usable and preserves the cosine
        space and logical-name metadata the collection was created with.
        """
        self._store.reset_collection()


def _to_metadata(chunk: Chunk) -> dict[str, str | int]:
    """Flatten a chunk's provenance into Chroma metadata.

    ``text`` is omitted: it is stored as the document body, and duplicating it
    would double the collection's size for no gain.
    """
    return {
        "document_checksum": chunk.document_checksum,
        "index": chunk.index,
        "page_number": chunk.page_number,
        "section": chunk.section.value,
        "section_title": chunk.section_title,
    }


def _from_document(document: Document) -> Chunk:
    """Rebuild a :class:`Chunk` from a LangChain ``Document`` returned by Chroma.

    Every field a citation needs travels in the metadata, so a search hit
    becomes a citable chunk without touching Postgres.
    """
    metadata = document.metadata
    return Chunk(
        id=str(document.id),
        document_checksum=str(metadata["document_checksum"]),
        index=int(metadata["index"]),
        text=document.page_content,
        page_number=int(metadata["page_number"]),
        section=SectionKind(metadata["section"]),
        section_title=str(metadata["section_title"]),
    )


def _build_filter(
    document_checksums: Sequence[str] | None,
    sections: Sequence[SectionKind] | None,
) -> dict[str, Any] | None:
    """Translate the interface's typed filters into Chroma's ``where`` dialect.

    Returns ``None`` when nothing is filtered, since Chroma treats an empty
    ``where`` as a malformed query rather than as "match everything".
    """
    clauses: list[dict[str, Any]] = []
    if document_checksums:
        clauses.append({"document_checksum": {"$in": list(document_checksums)}})
    if sections:
        clauses.append({"section": {"$in": [section.value for section in sections]}})
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}
