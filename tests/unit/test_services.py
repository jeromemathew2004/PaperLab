"""Unit tests for the composition root's retriever wiring.

The project's central experiment is dense versus BM25 versus hybrid, and it is
only runnable if all three are constructible from configuration. Until now only
``dense`` was, so these pin the thing that would silently un-run the thesis: a
strategy that is registered, named in ``configs/default.yaml``, and cannot
actually be built.

The lexical index is stubbed, because *when* it reloads is
``tests/unit/retrieval/test_corpus.py``'s subject and a database is not this
module's business.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core import services
from core.registry import RegistryError, available
from core.retrieval.bm25 import BM25Retriever
from core.retrieval.dense import DenseRetriever
from core.retrieval.hybrid import HybridRetriever
from core.services import AppSettings, build_retriever


class StubLexicalIndex:
    """Hands back a BM25 retriever without touching PostgreSQL."""

    def __init__(self) -> None:
        self._retriever = BM25Retriever(())
        self.calls = 0

    def retriever(self) -> BM25Retriever:
        self.calls += 1
        return self._retriever


@pytest.fixture
def lexical(monkeypatch: pytest.MonkeyPatch) -> StubLexicalIndex:
    stub = StubLexicalIndex()
    monkeypatch.setattr(services, "lexical_index", lambda: stub)
    return stub


def settings_for(retriever: str, tmp_path: Path) -> AppSettings:
    return AppSettings(retriever=retriever, chroma_dir=tmp_path / "chroma")


class TestEveryRegisteredStrategyIsBuildable:
    def test_dense(self, tmp_path: Path) -> None:
        assert isinstance(build_retriever(settings_for("dense", tmp_path)), DenseRetriever)

    def test_bm25(self, tmp_path: Path, lexical: StubLexicalIndex) -> None:
        built = build_retriever(settings_for("bm25", tmp_path))

        assert isinstance(built, BM25Retriever)
        assert lexical.calls == 1

    def test_hybrid_fuses_both_halves(self, tmp_path: Path, lexical: StubLexicalIndex) -> None:
        built = build_retriever(settings_for("hybrid", tmp_path))

        assert isinstance(built, HybridRetriever)
        kinds = {type(inner) for inner in built.retrievers}
        assert kinds == {DenseRetriever, BM25Retriever}

    def test_the_registry_and_the_builder_do_not_drift(
        self, tmp_path: Path, lexical: StubLexicalIndex
    ) -> None:
        """A strategy that registers but cannot be built is one the evaluation
        harness would report as missing rather than as broken.

        The non-empty assertion is not padding: iterating an empty list passes
        trivially, and this module sorts after ``test_registry.py``, whose
        fixture empties the real registry for the duration of each of its tests.
        This is what would catch that isolation breaking again.
        """
        names = available("retrieval")

        assert set(names) == {"dense", "bm25", "hybrid"}
        for name in names:
            build_retriever(settings_for(name, tmp_path))

    def test_dense_needs_no_database(self, tmp_path: Path) -> None:
        """It is the default precisely so an untouched checkout runs without one.
        No lexical stub here: reaching for it would raise."""
        assert build_retriever(settings_for("dense", tmp_path)) is not None


class TestUnknownStrategy:
    def test_is_reported_against_the_registry(self, tmp_path: Path) -> None:
        with pytest.raises(RegistryError, match="Unknown retrieval strategy"):
            build_retriever(settings_for("semantic-vibes", tmp_path))

    def test_the_message_lists_what_is_available(self, tmp_path: Path) -> None:
        with pytest.raises(RegistryError) as error:
            build_retriever(settings_for("nope", tmp_path))

        assert "hybrid" in str(error.value)


class TestSharedResources:
    def test_the_session_factory_is_one_pool_per_process(self) -> None:
        """Two pools would reach a connection limit at half the configured
        concurrency, and the API resolves through this same function."""
        assert services.session_factory() is services.session_factory()

    def test_the_lexical_index_is_one_per_process(self) -> None:
        """Rebuilding it per request would make every query pay O(corpus)."""
        assert services.lexical_index() is services.lexical_index()
