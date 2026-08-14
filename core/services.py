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

from core.agents.compare import PaperComparisonCrew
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
from core.llm.cache import JudgeCache
from core.llm.credentials import ProviderCredentials
from core.llm.fallback import FallbackProvider
from core.llm.ollama import DEFAULT_OLLAMA_BASE_URL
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
    "build_comparison_crew",
    "build_embedder",
    "build_engine",
    "build_heavy_provider",
    "build_ingestion_service",
    "build_pipeline",
    "build_provider",
    "build_review_crew",
    "build_reranker",
    "build_retriever",
    "build_vector_store",
    "configured_providers",
    "judge_cache",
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
    llm_provider: str = Field(
        default="ollama",
        description="A registered LLM provider: ollama, gemini, openrouter, groq, "
        "cerebras, nvidia_nim, or openai_compatible for any other endpoint speaking the "
        "OpenAI protocol. Ollama by default because it needs no key and costs nothing. "
        "cerebras and nvidia_nim are for testing/evaluation, not the production default.",
    )
    llm_model: str | None = Field(
        default=None,
        description="Model id for that provider. Unset uses the provider's own free-tier "
        "reference model, which is declared once in the provider's module rather than "
        "spread through the codebase -- so switching providers does not require also "
        "knowing their model names.",
    )
    llm_base_url: str | None = Field(
        default=None,
        description="Endpoint for 'openai_compatible'. Required for a self-hosted vLLM, "
        "LM Studio, LocalAI or Together/DeepInfra/Fireworks deployment; ignored by the "
        "named presets, which carry their own.",
    )
    ollama_base_url: str = Field(
        default=DEFAULT_OLLAMA_BASE_URL,
        description="Where the Ollama daemon listens. The default reaches one running on "
        "the same machine; a containerized deployment has no 'same machine' to fall back "
        "on -- its own localhost is never the host's -- so this must be set explicitly "
        "there, e.g. http://host.docker.internal:11434 to reach the host's daemon from "
        "inside Docker.",
    )
    llm_fallbacks: list[str] = Field(
        default_factory=list,
        description="Provider names to try, in order, when the primary is rate-limited or "
        'out of free quota. JSON list, e.g. ["groq", "ollama"]. A rate limit moves to the '
        "next; a retired or paid-only model fails outright and never falls through. Ending "
        "the chain at 'ollama' means exhausting every hosted quota degrades to a slower "
        "local answer rather than to none.",
    )
    llm_heavy_provider: str | None = Field(
        default=None,
        description="Optional second provider for the few calls a small local model is "
        "measurably not good enough for: intent routing, planning, synthesis, critique. "
        "Unset means one provider serves everything, which is the previous behaviour. Set "
        "it and 'llm_provider' becomes the light tier, keeping the high-volume retrieval "
        "grading local. See build_heavy_provider for the measurements behind the split.",
    )
    llm_heavy_model: str | None = Field(
        default=None,
        description="Model id for the heavy provider. Unset uses that provider's own "
        "free-tier default, exactly as 'llm_model' does for the light tier.",
    )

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


def build_one_provider(
    name: str, settings: AppSettings, *, model: str | None = None
) -> LLMProvider:
    """Construct a single named backend.

    Args:
        name: A registered provider name.
        settings: Platform configuration, for the endpoint and model overrides.
        model: Model id. ``None`` uses the provider's own default, which each
            provider module declares once -- so no model name is written down
            anywhere else and switching provider does not mean also knowing its
            catalogue.

    Returns:
        The provider, unvalidated. Construction is cheap and offline by design:
        an entry point that only lists papers must not need a model server.

    Raises:
        RegistryError: If ``name`` is not a registered provider.
        ValueError: If ``openai_compatible`` is chosen with no endpoint, which
            would otherwise silently address OpenAI -- the exact bug that made
            this layer provider-agnostic in name only.
    """
    provider_class = get_registered("llm", name)
    options: dict[str, object] = {}
    if model is not None:
        options["model"] = model
    # Resolved here rather than left to the provider's own os.environ fallback,
    # because a key in .env -- where this project documents every other setting
    # -- is invisible to that fallback. See core/llm/credentials.py.
    env_var = getattr(provider_class, "API_KEY_ENV_VAR", None)
    if env_var:
        key = ProviderCredentials().for_env_var(env_var)
        if key:
            options["api_key"] = key
    if name == "openai_compatible":
        if not settings.llm_base_url:
            raise ValueError(
                "LLM_PROVIDER=openai_compatible needs LLM_BASE_URL -- the endpoint to talk "
                "to. Use a named preset (openrouter, groq) to get one automatically, or "
                "set LLM_BASE_URL for a self-hosted vLLM / LM Studio / LocalAI server."
            )
        options["base_url"] = settings.llm_base_url
    elif name == "ollama":
        options["base_url"] = settings.ollama_base_url
    provider: LLMProvider = provider_class(**options)
    return provider


def build_provider(settings: AppSettings) -> LLMProvider:
    """Resolve the configured provider, wrapped in a fallback chain if one is set.

    The chain is what keeps a long evaluation alive across free-tier limits: a
    rate-limited backend hands off to the next, while a retired or paid-only
    model fails outright rather than cascading into something that bills.

    Returns:
        A single provider, or a :class:`~core.llm.fallback.FallbackProvider`
        over the primary followed by ``llm_fallbacks``. Either way it is an
        :class:`~core.llm.base.LLMProvider`, so nothing downstream can tell.
    """
    primary = build_one_provider(settings.llm_provider, settings, model=settings.llm_model)
    if not settings.llm_fallbacks:
        return primary
    # Each fallback takes its own default model: the primary's id is meaningless
    # to a different backend, and pinning one across providers is how a chain
    # ends up requesting a model the next service has never heard of.
    chain = [primary] + [build_one_provider(name, settings) for name in settings.llm_fallbacks]
    return FallbackProvider(chain)


def build_heavy_provider(settings: AppSettings) -> LLMProvider:
    """The provider for calls a small local model is measurably not good enough for.

    Falls back to :func:`build_provider` when no heavy tier is configured, so a
    single-provider deployment is unchanged and the split is opt-in.

    **Where the line is, and why it is there.** Measured on this corpus against
    ``llama3.2:3b`` -- the largest model that fits a 4GB GPU -- rather than
    assumed from parameter counts:

    ==================  ==============  ==============  =================
    Role                Local           Cloud           Calls per query
    ==================  ==============  ==============  =================
    Retrieval grading   3/3 labelled    3/3 labelled    up to 9
    Intent routing      6/8 labelled    8/8 labelled    1
    Cited synthesis     1 citation      5 citations     1
    ==================  ==============  ==============  =================

    Grading is where the calls are -- one per task per attempt, so most of an
    agentic run -- and local matches the cloud answer exactly, so it stays local.
    Routing and synthesis are one call each and local is visibly worse at both:
    it confuses ``comparison`` with ``qa``, and its "cited" answer was 164
    characters carrying a single citation where the cloud model produced five.
    Spending four cloud calls to keep the other nine local is the trade this
    encodes.
    """
    if settings.llm_heavy_provider is None:
        return build_provider(settings)
    heavy = build_one_provider(
        settings.llm_heavy_provider, settings, model=settings.llm_heavy_model
    )
    if not settings.llm_fallbacks:
        return heavy
    return FallbackProvider(
        [heavy] + [build_one_provider(name, settings) for name in settings.llm_fallbacks]
    )


def _provider_tiers(settings: AppSettings) -> tuple[LLMProvider, LLMProvider]:
    """The ``(light, heavy)`` pair an assembled pipeline runs on.

    Returns **one shared instance as both** when no heavy tier is configured,
    rather than two equivalent ones. A provider is not free to duplicate: each
    holds its own lazily-built chat model, and :class:`OllamaProvider` probes the
    daemon once per instance for ``supports_tools``, so building a second would
    add a round trip and a client to the default single-provider path that never
    asked for a split.
    """
    light = build_provider(settings)
    if settings.llm_heavy_provider is None:
        return light, light
    return light, build_heavy_provider(settings)


def configured_providers() -> dict[str, bool]:
    """Which registered providers have the credentials they need.

    Returns:
        Every registered provider name mapped to whether it could serve now.
        Ollama and a self-hosted ``openai_compatible`` endpoint need no key and
        report ``True``; hosted presets report whether their key is set.

    Registration itself stays unconditional, and that is deliberate. Registering
    only credentialed providers would make the registry's contents depend on the
    environment -- so a test's outcome would depend on whether a developer
    happened to have a key exported, and CI and a laptop would disagree about
    what exists. The vocabulary is fixed; *usability* is what varies, and that is
    what this reports. ``GET /v1/config`` surfaces it so a client offers only
    backends that can actually answer.
    """
    credentials = ProviderCredentials()
    usable: dict[str, bool] = {}
    for name in available("llm"):
        provider_class = get_registered("llm", name)
        env_var = getattr(provider_class, "API_KEY_ENV_VAR", None)
        usable[name] = bool(credentials.for_env_var(env_var)) if env_var else True
    return usable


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


@lru_cache(maxsize=1)
def judge_cache() -> JudgeCache:
    """The process's judge-response cache (``PRD.md`` §9), shared across experiments.

    Cached for the same reason ``lexical_index`` is: it is a process-level
    resource, not a per-call one, and a fresh cache per call would defeat the
    point -- a later rerun of an unchanged experiment could never hit it.
    """
    return JudgeCache()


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
    """Retrieve → rerank → generate → cite, in one pass.

    The single model call here *is* the cited answer, which is the one thing a
    3B model was measured to do poorly (see :func:`build_heavy_provider`), so it
    takes the heavy tier.
    """
    return LinearPipeline(
        build_retriever(settings),
        build_heavy_provider(settings),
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
    light, heavy = _provider_tiers(settings)
    retriever = build_retriever(settings)
    crew_options = {} if max_papers is None else {"max_papers": max_papers}
    return LiteratureReviewCrew(
        RetrievalAgent(retriever, light, reranker=build_reranker(settings)),
        heavy,
        retriever,
        unit_of_work(),
        critique=CritiqueAgent(heavy) if settings.critique else None,
        **crew_options,  # type: ignore[arg-type]
    )


def build_comparison_crew(settings: AppSettings) -> PaperComparisonCrew:
    """Assemble the paper comparison crew.

    Same tiering as the review crew: the per-paper retrieval runs on the light
    tier, the synthesis and critique on the heavy one.

    Needs PostgreSQL, and more strictly than a review does -- a comparison
    resolves the caller's paper ids to bibliographic records and refuses to run
    if any of them is unknown.
    """
    light, heavy = _provider_tiers(settings)
    return PaperComparisonCrew(
        RetrievalAgent(build_retriever(settings), light, reranker=build_reranker(settings)),
        heavy,
        unit_of_work(),
        critique=CritiqueAgent(heavy) if settings.critique else None,
    )


def _build_agentic(settings: AppSettings) -> PipelineStrategy:
    """Supervisor-free research run: plan → fan out → merge → synthesize → critique.

    The two tiers meet here. The retrieval agent grades and rewrites once per
    task per attempt, so it makes most of the calls in a run and takes the light
    tier; planning, synthesis and critique are one call each and take the heavy
    one. With both tiers configured this is the difference between roughly
    thirteen cloud calls per question and four.
    """
    light, heavy = _provider_tiers(settings)
    return AgenticPipeline(
        ResearchOrchestrator(
            RetrievalAgent(
                build_retriever(settings),
                light,
                reranker=build_reranker(settings),
            ),
            SynthesisAgent(heavy),
            heavy,
            critique=CritiqueAgent(heavy) if settings.critique else None,
        )
    )


_PIPELINE_BUILDERS: dict[str, Callable[[AppSettings], PipelineStrategy]] = {
    "linear": _build_linear,
    "agentic": _build_agentic,
}
