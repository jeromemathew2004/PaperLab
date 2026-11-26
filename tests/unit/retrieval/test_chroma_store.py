"""Unit tests for :class:`ChromaVectorStore`.

These run against a real in-memory ChromaDB rather than a mocked one -- Chroma is
an embedded library with no network or model download, so faking it would only
test the mock. What *is* faked is the embedder
(:class:`tests.fixtures.embedder.KeywordEmbedder`), which keeps weights out of
the default test run and makes similarity scores exactly predictable.

The properties worth pinning here are the ones that fail silently in production:
a chunk that does not survive the round trip loses its citation, a score sorted
the wrong way inverts every ranking downstream, and a collection name shared
between two embedding models mixes incompatible vectors.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from core import registry
from core.chunking.chunk import Chunk, make_chunk_id
from core.parser.document import SectionKind
from core.retrieval.vector_store import ChromaVectorStore, VectorStore
from tests.fixtures.embedder import KeywordEmbedder

CHECKSUM_A = "a" * 64
CHECKSUM_B = "b" * 64


def make_chunk(
    checksum: str,
    index: int,
    text: str,
    section: SectionKind = SectionKind.METHODOLOGY,
    page_number: int = 1,
) -> Chunk:
    return Chunk(
        id=make_chunk_id(checksum, index),
        document_checksum=checksum,
        index=index,
        text=text,
        page_number=page_number,
        section=section,
        section_title=section.value.replace("_", " ").title(),
    )


@pytest.fixture
def embedder() -> KeywordEmbedder:
    return KeywordEmbedder()


@pytest.fixture
def store(embedder: KeywordEmbedder, tmp_path: Path) -> ChromaVectorStore:
    """A store isolated to this test.

    Each test gets its own ``persist_directory`` because Chroma's *in-memory*
    backend is process-global: two clients constructed with default settings
    share one database, so an in-memory store would leak state between tests.
    A per-test directory is the isolation boundary that actually holds.
    """
    return ChromaVectorStore(embedder, persist_directory=str(tmp_path))


@pytest.fixture
def corpus() -> list[Chunk]:
    return [
        make_chunk(CHECKSUM_A, 0, "alpha methods", SectionKind.METHODOLOGY, page_number=2),
        make_chunk(CHECKSUM_A, 1, "beta results", SectionKind.RESULTS, page_number=5),
        make_chunk(CHECKSUM_B, 0, "gamma discussion", SectionKind.DISCUSSION, page_number=3),
    ]


@pytest.fixture
def populated(store: ChromaVectorStore, corpus: Sequence[Chunk]) -> ChromaVectorStore:
    store.add(corpus)
    return store


class TestRegistration:
    def test_resolves_by_config_name(self) -> None:
        assert registry.get("vector_store", "chromadb") is ChromaVectorStore

    def test_implements_the_interface(self, store: ChromaVectorStore) -> None:
        assert isinstance(store, VectorStore)


class TestCollectionNaming:
    def test_exposes_the_logical_name(self, store: ChromaVectorStore) -> None:
        """Callers, API responses and IndexVersion rows see `::`, not the sanitized form."""
        assert store.collection_name == "fake::v1"

    def test_version_is_part_of_the_namespace(
        self, embedder: KeywordEmbedder, tmp_path: Path
    ) -> None:
        store = ChromaVectorStore(embedder, version="v2", persist_directory=str(tmp_path))
        assert store.collection_name == "fake::v2"

    def test_different_models_do_not_share_a_collection(self, tmp_path: Path) -> None:
        """The invariant the namespace exists for: no mixing vectors across models.

        Both stores deliberately share one database, so this proves the
        *namespace* separates them -- not that two databases happen to be empty.
        """
        directory = str(tmp_path)
        first = ChromaVectorStore(KeywordEmbedder(name="modela"), persist_directory=directory)
        second = ChromaVectorStore(KeywordEmbedder(name="modelb"), persist_directory=directory)
        first.add([make_chunk(CHECKSUM_A, 0, "alpha methods")])
        assert first.count() == 1
        assert second.count() == 0

    def test_different_versions_do_not_share_a_collection(self, tmp_path: Path) -> None:
        """Same model, bumped index version: also a separate collection."""
        directory = str(tmp_path)
        v1 = ChromaVectorStore(KeywordEmbedder(), version="v1", persist_directory=directory)
        v2 = ChromaVectorStore(KeywordEmbedder(), version="v2", persist_directory=directory)
        v1.add([make_chunk(CHECKSUM_A, 0, "alpha methods")])
        assert v1.count() == 1
        assert v2.count() == 0


class TestAdd:
    def test_returns_the_number_written(
        self, store: ChromaVectorStore, corpus: list[Chunk]
    ) -> None:
        assert store.add(corpus) == 3
        assert store.count() == 3

    def test_empty_input_is_a_no_op(self, store: ChromaVectorStore) -> None:
        assert store.add([]) == 0
        assert store.count() == 0

    def test_uses_the_passage_side_of_the_embedder(
        self, store: ChromaVectorStore, embedder: KeywordEmbedder, corpus: list[Chunk]
    ) -> None:
        """Indexed text must get the passage prefix; the models are asymmetric."""
        store.add(corpus)
        assert embedder.embedded_passages == [chunk.text for chunk in corpus]
        assert embedder.embedded_queries == []

    def test_re_adding_upserts_rather_than_duplicating(
        self, populated: ChromaVectorStore, corpus: list[Chunk]
    ) -> None:
        """Deterministic chunk ids make re-ingestion idempotent."""
        populated.add(corpus)
        assert populated.count() == 3

    def test_rejects_duplicate_ids_within_one_call(self, store: ChromaVectorStore) -> None:
        chunk = make_chunk(CHECKSUM_A, 0, "alpha methods")
        with pytest.raises(ValueError, match="Duplicate chunk ids"):
            store.add([chunk, chunk])


class TestSearch:
    def test_ranks_the_matching_chunk_first(self, populated: ChromaVectorStore) -> None:
        assert populated.search("beta", k=3)[0].chunk.text == "beta results"

    def test_scores_are_similarities_not_distances(self, populated: ChromaVectorStore) -> None:
        """Higher must mean better, or every downstream ranking inverts."""
        results = populated.search("alpha", k=3)
        assert results[0].score == pytest.approx(1.0)
        assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)

    def test_respects_k(self, populated: ChromaVectorStore) -> None:
        assert len(populated.search("alpha", k=2)) == 2

    def test_returns_fewer_than_k_when_the_collection_is_smaller(
        self, populated: ChromaVectorStore
    ) -> None:
        assert len(populated.search("alpha", k=50)) == 3

    def test_empty_collection_returns_nothing(self, store: ChromaVectorStore) -> None:
        assert store.search("alpha", k=5) == ()

    def test_uses_the_query_side_of_the_embedder(
        self, populated: ChromaVectorStore, embedder: KeywordEmbedder
    ) -> None:
        populated.search("alpha", k=1)
        assert embedder.embedded_queries == ["alpha"]

    @pytest.mark.parametrize("query", ["", "   "])
    def test_rejects_empty_query(self, populated: ChromaVectorStore, query: str) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            populated.search(query)

    @pytest.mark.parametrize("k", [0, -1])
    def test_rejects_non_positive_k(self, populated: ChromaVectorStore, k: int) -> None:
        with pytest.raises(ValueError, match="k must be at least 1"):
            populated.search("alpha", k=k)


class TestChunkRoundTrip:
    def test_recovers_the_chunk_exactly(
        self, populated: ChromaVectorStore, corpus: list[Chunk]
    ) -> None:
        """Every citation field must survive storage, or a hit cannot be cited."""
        assert populated.search("alpha", k=1)[0].chunk == corpus[0]

    def test_preserves_provenance_fields(self, populated: ChromaVectorStore) -> None:
        chunk = populated.search("beta", k=1)[0].chunk
        assert chunk.page_number == 5
        assert chunk.section is SectionKind.RESULTS
        assert chunk.section_title == "Results"
        assert chunk.document_checksum == CHECKSUM_A
        assert chunk.index == 1


class TestFiltering:
    def test_by_document(self, populated: ChromaVectorStore) -> None:
        results = populated.search("alpha", k=5, document_checksums=[CHECKSUM_B])
        assert {r.chunk.document_checksum for r in results} == {CHECKSUM_B}

    def test_by_multiple_documents(self, populated: ChromaVectorStore) -> None:
        results = populated.search("alpha", k=5, document_checksums=[CHECKSUM_A, CHECKSUM_B])
        assert len(results) == 3

    def test_by_section(self, populated: ChromaVectorStore) -> None:
        results = populated.search("alpha", k=5, sections=[SectionKind.RESULTS])
        assert [r.chunk.section for r in results] == [SectionKind.RESULTS]

    def test_both_filters_are_combined(self, populated: ChromaVectorStore) -> None:
        results = populated.search(
            "alpha", k=5, document_checksums=[CHECKSUM_A], sections=[SectionKind.RESULTS]
        )
        assert len(results) == 1
        assert results[0].chunk.text == "beta results"

    def test_contradictory_filters_return_nothing(self, populated: ChromaVectorStore) -> None:
        results = populated.search(
            "alpha", k=5, document_checksums=[CHECKSUM_B], sections=[SectionKind.RESULTS]
        )
        assert results == ()

    @pytest.mark.parametrize("empty", [[], ()])
    def test_empty_filter_means_no_restriction(
        self, populated: ChromaVectorStore, empty: Sequence[str]
    ) -> None:
        """An empty selection is 'no filter', not 'match nothing' -- see VectorStore.search."""
        assert len(populated.search("alpha", k=5, document_checksums=empty)) == 3


class TestSearchByVector:
    def test_matches_the_text_search(
        self, populated: ChromaVectorStore, embedder: KeywordEmbedder
    ) -> None:
        by_text = populated.search("gamma", k=3)
        by_vector = populated.search_by_vector(embedder.embed_query("gamma"), k=3)
        assert [r.chunk.id for r in by_text] == [r.chunk.id for r in by_vector]

    def test_rejects_a_wrongly_sized_vector(self, populated: ChromaVectorStore) -> None:
        """Guards against searching a collection with another model's vectors."""
        with pytest.raises(ValueError, match="dimensions"):
            populated.search_by_vector((0.1, 0.2), k=1)


class TestDelete:
    def test_removes_every_chunk_of_one_paper(self, populated: ChromaVectorStore) -> None:
        assert populated.delete_document(CHECKSUM_A) == 2
        assert populated.count() == 1

    def test_leaves_other_papers_alone(self, populated: ChromaVectorStore) -> None:
        populated.delete_document(CHECKSUM_A)
        remaining = populated.search("gamma", k=5)
        assert {r.chunk.document_checksum for r in remaining} == {CHECKSUM_B}

    def test_unknown_paper_is_not_an_error(self, populated: ChromaVectorStore) -> None:
        assert populated.delete_document("f" * 64) == 0
        assert populated.count() == 3

    def test_drop_empties_the_collection(self, populated: ChromaVectorStore) -> None:
        populated.drop()
        assert populated.count() == 0

    def test_store_is_still_usable_after_drop(self, populated: ChromaVectorStore) -> None:
        """Dropping empties the collection; it must not leave a dead handle."""
        populated.drop()
        assert populated.search("alpha", k=5) == ()
        populated.add([make_chunk(CHECKSUM_A, 0, "alpha methods")])
        assert populated.count() == 1


class TestPersistence:
    def test_survives_a_new_store_over_the_same_directory(self, tmp_path: Path) -> None:
        directory = str(tmp_path)
        first = ChromaVectorStore(KeywordEmbedder(), persist_directory=directory)
        first.add([make_chunk(CHECKSUM_A, 0, "alpha methods")])

        reopened = ChromaVectorStore(KeywordEmbedder(), persist_directory=directory)
        assert reopened.count() == 1
        assert reopened.search("alpha", k=1)[0].chunk.text == "alpha methods"
