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

from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.orm import Session, sessionmaker

from core.agents.critique import CritiqueAgent
from core.agents.orchestrator import ResearchOrchestrator
from core.agents.pipeline import AgenticPipeline
from core.agents.retrieval import RetrievalAgent
from core.agents.review import LiteratureReviewCrew
from core.agents.synthesis import SynthesisAgent
from core.chunking.recursive import RecursiveChunker
from core.db.session import build_engine as build_db_engine
from core.db.session import build_session_factory
from core.db.unit_of_work import UnitOfWorkFactory, sqlalchemy_unit_of_work
from core.embeddings.embedder import Embedder
from core.engine import RAGEngine
from core.generation.base import PipelineStrategy
from core.generation.linear import LinearPipeline
from core.ingestion import IngestionService
from core.llm.base import LLMProvider
from core.parser.loader import PdfLoader
from core.registry import RegistryError, available
from core.registry import get as get_registered
from core.reranking.base import Reranker
from core.retrieval.base import Retriever
from core.retrieval.corpus import LexicalIndex
from core.retrieval.dense import DenseRetriever
from core.retrieval.hybrid import HybridRetriever
from core.retrieval.vector_store.base import VectorStore
from core.retrieval.vector_store.chroma import ChromaVectorStore

__all__ = [
    "AppSettings",
    "build_embedder",
    "build_engine",
    "build_ingestion_service",
    "build_pipeline",
    "build_provider",
    "build_review_crew",
    "build_reranker",
    "build_retriever",
    "build_vector_store",
    "lexical_index",
    "session_factory",
    "unit_of_work",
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

    pipeline: str = Field(
        default="linear",
        description="A registered pipeline strategy: 'linear' or 'agentic'. Linear by "
        "default because it is the known-good path and costs one model call; agentic "
        "costs several and is the thing being measured against it (ADR-0010).",
    )
    critique: bool = Field(
        default=True,
        description="Whether the agentic pipeline reviews its own answer. Off drops the "
        "critique agent, which is the first cut in the triage order -- so making that cut "
        "is a configuration change rather than a code change. Ignored by 'linear'.",
    )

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


@lru_cache(maxsize=1)
def session_factory() -> sessionmaker[Session]:
    """One connection pool for the process, shared by everything that needs SQL.

    Cached because a pool is a process-level resource: building one per call
    would open a new set of connections for every request and leave the previous
    set to be reclaimed by the garbage collector. The API's dependency layer
    resolves through here rather than keeping its own, so the lexical index and
    the request handlers cannot end up on different pools.
    """
    return build_session_factory(build_db_engine())


def unit_of_work() -> UnitOfWorkFactory:
    """Open a transaction on the shared pool and yield its repositories."""
    return sqlalchemy_unit_of_work(session_factory())


@lru_cache(maxsize=1)
def lexical_index() -> LexicalIndex:
    """The process's BM25 index, kept current by a corpus fingerprint.

    Cached for the same reason the pool is, and more sharply: the index is the
    expensive thing: rebuilding it per request would be O(corpus) every time.
    See :mod:`core.retrieval.corpus` for why currency is established by asking
    rather than by an ingestion trigger.
    """
    return LexicalIndex(unit_of_work())


def build_ingestion_service(settings: AppSettings) -> IngestionService:
    """Assemble the full PDF → Postgres + Chroma path.

    Requires a reachable PostgreSQL, since the service writes paper and chunk
    rows before the vectors: that ordering is what guarantees nothing is ever
    marked ``ready`` without vectors behind it.
    """
    return IngestionService(
        loader=PdfLoader(),
        chunker=RecursiveChunker(),
        vector_store=build_vector_store(settings),
        unit_of_work=unit_of_work(),
    )


def build_retriever(settings: AppSettings) -> Retriever:
    """Build the configured retrieval strategy over the persisted index.

    All three strategies are constructible, which is what makes the project's
    central experiment -- dense versus BM25 versus hybrid -- a config change
    rather than a code change.

    ``bm25`` and ``hybrid`` need the chunk corpus in this process's memory, so
    they resolve through :func:`lexical_index` and therefore require a reachable
    PostgreSQL. ``dense`` does not: it queries the vector store directly, which
    is why it stays the default for a checkout with no database.

    Raises:
        RegistryError: If ``settings.retriever`` names no registered strategy.
    """
    if settings.retriever == "dense":
        return DenseRetriever(build_vector_store(settings))
    if settings.retriever == "bm25":
        return lexical_index().retriever()
    if settings.retriever == "hybrid":
        return HybridRetriever(
            [DenseRetriever(build_vector_store(settings)), lexical_index().retriever()]
        )
    raise RegistryError(
        f"Unknown retrieval strategy {settings.retriever!r}. Available: {available('retrieval')}."
    )


def build_reranker(settings: AppSettings) -> Reranker | None:
    """Resolve the configured reranker, or ``None`` when none is configured.

    Unset is a supported configuration rather than a degraded one: running with
    and without a reranker is one of the comparisons the evaluation harness
    makes.
    """
    if settings.reranker is None:
        return None
    reranker_class = get_registered("reranking", settings.reranker)
    reranker: Reranker = reranker_class()
    return reranker


def build_pipeline(settings: AppSettings) -> PipelineStrategy:
    """Assemble the configured pipeline strategy.

    A table of builders rather than ``registry.get("pipeline", name)()``: the
    registry resolves a *name to a class*, and these two classes take entirely
    different constructor arguments -- one takes a retriever and a provider, the
    other takes an orchestrator holding three agents. Assembling them is the
    composition root's job, which is what this module is. The registry still
    owns the vocabulary, so an unknown name is reported against the same list
    configuration is validated by.

    Raises:
        RegistryError: If ``settings.pipeline`` names no registered strategy.
    """
    builder = _PIPELINE_BUILDERS.get(settings.pipeline)
    if builder is None:
        raise RegistryError(
            f"Unknown pipeline strategy {settings.pipeline!r}. Available: {available('pipeline')}."
        )
    return builder(settings)


def build_engine(settings: AppSettings) -> RAGEngine:
    """Assemble the question-answering path behind the configured strategy."""
    return RAGEngine(build_pipeline(settings))


def _build_linear(settings: AppSettings) -> PipelineStrategy:
    """Retrieve → rerank → generate → cite, in one pass."""
    return LinearPipeline(
        build_retriever(settings),
        build_provider(settings),
        reranker=build_reranker(settings),
    )


def build_review_crew(
    settings: AppSettings, *, max_papers: int | None = None
) -> LiteratureReviewCrew:
    """Assemble the literature review crew.

    Args:
        settings: Platform configuration.
        max_papers: Papers to cover. ``None`` uses the crew's own default --
            passed through rather than defaulted here, so there is one place
            that decides how wide a review is.

    Needs PostgreSQL: choosing which papers a topic is about reads their
    bibliographic records, which is what lets the synthesis attribute a claim to
    a named paper rather than to a checksum.
    """
    provider = build_provider(settings)
    retriever = build_retriever(settings)
    crew_options = {} if max_papers is None else {"max_papers": max_papers}
    return LiteratureReviewCrew(
        RetrievalAgent(retriever, provider, reranker=build_reranker(settings)),
        provider,
        retriever,
        unit_of_work(),
        critique=CritiqueAgent(provider) if settings.critique else None,
        **crew_options,  # type: ignore[arg-type]
    )


def _build_agentic(settings: AppSettings) -> PipelineStrategy:
    """Supervisor-free research run: plan → fan out → merge → synthesize → critique.

    Every agent shares one provider. Pointing the planner or the grader at a
    larger model is a real deployment option (ADR-0009 exists so it is a config
    edit), but it needs a second set of provider settings, so it lands with the
    YAML pipeline configuration in Phase 4 rather than as an environment
    variable nobody would find.
    """
    provider = build_provider(settings)
    return AgenticPipeline(
        ResearchOrchestrator(
            RetrievalAgent(
                build_retriever(settings),
                provider,
                reranker=build_reranker(settings),
            ),
            SynthesisAgent(provider),
            provider,
            critique=CritiqueAgent(provider) if settings.critique else None,
        )
    )


_PIPELINE_BUILDERS: dict[str, Callable[[AppSettings], PipelineStrategy]] = {
    "linear": _build_linear,
    "agentic": _build_agentic,
}
