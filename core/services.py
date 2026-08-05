"""The composition root: settings in, wired services out.

Every entry point into the platform -- the ``rag`` CLI today, the REST API from
Days 15-16, the experiment runner later -- needs the same objects assembled the
same way: a loader, a chunker, an embedder behind a vector store, a retriever, a
reranker, a provider, a pipeline strategy. Building them is not business logic
and must not live in any one entry point, or the second entry point either
duplicates it or quietly diverges from it. It lives here, and callers ask for a
finished service.

That is what keeps the CLI a thin shell: ``rag ask`` resolves settings, calls
:func:`build_engine`, and prints what comes back. It contains no pipeline of its
own, so a fix to retrieval reaches the CLI and the API at once.

**Relationship to the Phase 4 pipeline builder.** This is its seed, not a rival.
Component choices are already expressed as registry names resolved through
:mod:`core.registry`, so ``PipelineBuilder`` becomes "read the YAML into
:class:`AppSettings` and call these functions" rather than a second wiring
mechanism to keep in step. Settings come from the environment for now because
that is what an untouched checkout can supply; ``configs/*.yaml`` layers on top
later without changing these signatures.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.chunking.recursive import RecursiveChunker
from core.db.session import build_engine as build_db_engine
from core.db.session import build_session_factory
from core.db.unit_of_work import sqlalchemy_unit_of_work
from core.embeddings.embedder import Embedder
from core.engine import RAGEngine
from core.generation.linear import LinearPipeline
from core.ingestion import IngestionService
from core.llm.base import LLMProvider
from core.parser.loader import PdfLoader
from core.registry import get as get_registered
from core.retrieval.base import Retriever
from core.retrieval.dense import DenseRetriever
from core.retrieval.vector_store.base import VectorStore
from core.retrieval.vector_store.chroma import ChromaVectorStore

__all__ = [
    "AppSettings",
    "build_embedder",
    "build_engine",
    "build_ingestion_service",
    "build_provider",
    "build_vector_store",
]


class AppSettings(BaseSettings):
    """Everything an entry point needs to assemble the platform.

    Read from the environment (and ``.env``), because a fresh checkout has no
    config file and must still run. Every field is overridable by a CLI flag,
    which is why they are plain values rather than resolved objects.

    Generated state lives under :attr:`data_dir` and never inside the source
    tree: indexes, caches and exports are outputs, not code, and keeping them
    together is what makes "delete the generated state" a single safe action.
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", env_file=".env")

    papers_dir: Path = Field(
        default=Path("datasets/papers"),
        description="Where source PDFs live. Git-ignored: papers are inputs, often "
        "licence-restricted, and never belong in repository history.",
    )
    data_dir: Path = Field(
        default=Path("data"),
        description="Root for all generated runtime state.",
    )
    chroma_dir: Path = Field(
        default=Path("data/chroma"),
        description="Vector index location. Persistent on purpose -- Chroma's "
        "in-memory backend is process-global, so an in-memory index would both "
        "vanish between commands and be shared between unrelated ones.",
    )

    embedding_model: str = Field(default="bge-small", description="A registered embedder.")
    retriever: str = Field(default="dense", description="A registered retrieval strategy.")
    reranker: str | None = Field(
        default=None,
        description="A registered reranker, or unset to skip reranking. Unset by "
        "default because the cross-encoder downloads ~2GB on first use, which is a "
        "poor surprise for someone running their first command.",
    )
    llm_provider: str = Field(default="ollama", description="A registered LLM provider.")
    llm_model: str = Field(default="llama3.2:3b", description="Model id for that provider.")

    def ensure_directories(self) -> None:
        """Create the configured directories if they do not exist.

        Called by entry points before doing work, so a first run succeeds
        instead of failing on a missing directory the user was never told to
        make.
        """
        for directory in (self.papers_dir, self.data_dir, self.chroma_dir):
            directory.mkdir(parents=True, exist_ok=True)


def build_embedder(settings: AppSettings) -> Embedder:
    """Resolve the configured embedder through the registry."""
    embedder_class = get_registered("embeddings", settings.embedding_model)
    embedder: Embedder = embedder_class()
    return embedder


def build_vector_store(settings: AppSettings) -> VectorStore:
    """Build the vector store, on disk at :attr:`AppSettings.chroma_dir`.

    The store owns its embedder, which is what makes "never mix vectors across
    models" structural: a change to ``embedding_model`` lands in a different
    collection rather than corrupting the existing one.
    """
    return ChromaVectorStore(
        build_embedder(settings),
        persist_directory=str(settings.chroma_dir),
    )


def build_provider(settings: AppSettings) -> LLMProvider:
    """Resolve and construct the configured LLM provider.

    Not validated here: construction is cheap and offline by design, and an
    entry point that only lists papers should not need a running model server.
    Callers that are about to generate call ``validate()`` themselves.
    """
    provider_class = get_registered("llm", settings.llm_provider)
    provider: LLMProvider = provider_class(settings.llm_model)
    return provider


def build_ingestion_service(settings: AppSettings) -> IngestionService:
    """Assemble the full PDF → Postgres + Chroma path.

    Requires a reachable PostgreSQL, since the service writes paper and chunk
    rows before the vectors: that ordering is what guarantees nothing is ever
    marked ``ready`` without vectors behind it.
    """
    session_factory = build_session_factory(build_db_engine())
    return IngestionService(
        loader=PdfLoader(),
        chunker=RecursiveChunker(),
        vector_store=build_vector_store(settings),
        unit_of_work=sqlalchemy_unit_of_work(session_factory),
    )


def build_retriever(settings: AppSettings) -> Retriever:
    """Build the configured retrieval strategy over the persisted index.

    Only ``dense`` is constructible from settings alone. BM25 needs the chunk
    corpus in memory and hybrid needs both, and neither can be built without a
    corpus source -- the same gap recorded in :mod:`core.engine` as the lexical
    index refresh. Rather than half-build them, this raises with the reason.
    """
    if settings.retriever != "dense":
        raise ValueError(
            f"Only the 'dense' retriever can currently be built from configuration; "
            f"got {settings.retriever!r}. BM25 and hybrid need the chunk corpus loaded "
            f"in memory, which is the lexical-index question core/engine.py records as "
            f"open until the ingestion trigger exists."
        )
    return DenseRetriever(build_vector_store(settings))


def build_engine(settings: AppSettings) -> RAGEngine:
    """Assemble the question-answering path: retriever → reranker → provider."""
    reranker = None
    if settings.reranker is not None:
        reranker_class = get_registered("reranking", settings.reranker)
        reranker = reranker_class()
    return RAGEngine(
        LinearPipeline(
            build_retriever(settings),
            build_provider(settings),
            reranker=reranker,
        )
    )
