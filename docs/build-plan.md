# 30-Day Build Plan

The day-by-day schedule for the initial full-scope MVP. `implementation_plan.md`
defines *what* each phase contains and in what dependency order; this file maps
those phases onto calendar days and records the current position.

## Branches

- **`develop`** — every development commit lands here, and it is pushed to GitHub
  as the working branch (off-machine backup). This is the source of truth for the
  build, and the **only** branch that carries the planning and process documents.
- **`main`** — the repository's default branch and public face. Today it holds
  only `README.md` and `LICENSE`, on an orphan commit with no shared history with
  `develop`. At release it gains the **shipped code and nothing else**.

### What `main` must never contain

The planning and process documents stay on `develop` permanently. They are how
the project was built, not what was built, and the public branch is not the place
for them:

`CLAUDE.md` · `PROGRESS.md` · `PRD.md` · `system_design_document.md` ·
`implementation_plan.md` · `suggested_model_architecture.md` · `docs/`

`docs/` is excluded **entirely**, ADRs included. Anything on `main` that wants to
reference an ADR links to it on `develop` with a `../../blob/develop/…` URL, the
way the README's build-plan link already does.

### Releasing to `main`

Because of the exclusion list, releasing is **not** a merge or a force-push —
`git push --force origin develop:main` would publish every document above and is
specifically the wrong command here. Instead, copy the allowed paths onto `main`
explicitly. An allowlist, not a delete-list: a file added later is off `main`
until someone consciously adds it.

```bash
git checkout main
git checkout develop -- \
  core/ api/ frontend/ tests/ configs/ docker/ alembic/ \
  pyproject.toml uv.lock requirements.txt requirements-dev.txt alembic.ini \
  .python-version .gitignore .gitattributes .github/
git status              # confirm nothing from the exclusion list is staged
git commit -m "Release v1"
```

`alembic/` and `alembic.ini` travel together and neither is optional: PostgreSQL
is required, the schema is created by migrations rather than `create_all`, and
the Alembic CLI reads `script_location` from the ini file at the repository
root. Shipping the directory without the ini leaves `alembic upgrade head`
broken, which is the same defect one step removed.

`README.md` and `LICENSE` are deliberately absent from that list: `main` owns its
own README (a landing page, not the development one), so copying `develop`'s over
it would be a regression.

**Outstanding fix on `main`:** its README links to `PRD.md`,
`system_design_document.md`, `implementation_plan.md` and four ADRs using
*relative* paths. Those files are not on `main` and never will be, so the links
are already broken there. Repoint them at `develop`
(`../../blob/develop/PRD.md`, and so on) the way the build-plan link on line 11
already does. Worth doing before Day 29 — it is a visible defect on the
repository's landing page.

Do not release until the full feature set is usable end to end.

---

## Current position

**Last completed:** Day 10 — reranking (`core/reranking/`): the `Reranker`
interface and `CrossEncoderReranker`, registered as `bge-reranker-v2-m3`. Week 1
and the retrieval half of Week 2 are done.

✅ **Pushed, and CI is green on both jobs.** The `persistence` job ran the
`postgres`-marked tests against a real PostgreSQL 16 for the first time — 21
passed. **Days 6-7 are now genuinely verified**, not written-but-unproven, and
the two-store ingestion path is confirmed against the real schema.

The first run failed, as this section predicted it would. Two real defects, both
invisible without a live database, both now fixed:

1. **The fixture's Alembic URL was ignored.** `alembic/env.py` takes its URL
   from `DATABASE_URL` and overwrites `sqlalchemy.url` unconditionally — that is
   what guarantees migrations and the app cannot target different databases. The
   `postgres_engine` fixture set that same option and assumed it stuck, so its
   `upgrade`/`downgrade` ran against the `DatabaseSettings` default
   (`research_rag`) instead of `TEST_DATABASE_URL`. All 20 tests errored with
   `database "research_rag" does not exist`. CI's two migration *steps* passed
   throughout because they set `DATABASE_URL` explicitly, which is exactly why
   the mismatch stayed hidden — and the documented local procedure below would
   have failed identically. The fixture now sets the variable, scoped to the two
   Alembic calls.
2. **The drift check flagged a false positive** — the third candidate this
   section named. `Chunk.section` is an `Enum(native_enum=False,
   create_constraint=True)`, so SQLAlchemy attaches its CHECK behind a
   `_create_rule`, evaluated only while emitting DDL. Alembic 1.19's new
   check-constraint autogenerate plugin skips rule-guarded constraints when
   reading metadata but still reflects them from the database, so
   `ck_chunk_section` — declared identically in the models *and* the migration —
   read as a constraint to drop. That one class of false positive is now
   filtered, with the exempt names derived from the metadata and a test pinning
   the exemption to exactly `ck_chunk_section` so it cannot widen unnoticed.

Neither was a schema defect: the migration applies, reverses, and matches the
models. Worth not re-litigating — the guarantee in `env.py` is deliberate, and
programmatic callers must set `DATABASE_URL` rather than the config option.

The 8 reranking integration tests remain unrun anywhere — they download ~2GB of
weights, and like the embedding ones they are excluded from CI by design. Run
them deliberately (`uv run pytest -m integration`) before trusting any claim
about ranking *quality*; the unit suite proves the wiring, not the model.

**Next up:** Day 11 — `core/llm/`: the `LLMProvider` ABC, `OllamaProvider`, and
`OpenAICompatibleProvider`. Nothing is half-written. What is in place for it:

- Both providers wrap LangChain chat models and yield a `BaseChatModel`
  (ADR-0009); `langchain-ollama` and `langchain-openai` are already dependencies.
- `supports_tools` is a real capability flag the Day-14 orchestrator branches on,
  not documentation — small local models degrade at tool calling first.
- `OllamaProvider` validates at startup (installed, running, model present) with
  an actionable error, and never auto-downloads a model.
- **Unresolved:** `BM25Retriever` builds its index once at construction and does
  not see later ingestion. Fine for the benchmark corpus, but the eventual
  `RAGEngine`/API needs a deliberate answer for how the lexical index is
  refreshed after an upload. Decide it when the engine is wired (Day 12).

**Two-store consistency (decided in Days 6-7, worth not re-litigating):**
Postgres and Chroma cannot share a transaction, so ordering is the mechanism —
Postgres commits the paper as `processing` with its chunks, then Chroma takes
the vectors, then Postgres flips to `ready`. A vector-write failure marks the
paper `failed` and re-raises. Nothing is ever `ready` without vectors behind it,
which is the one state that would silently return empty results for a paper the
user can see listed.

### How to verify the checkout is healthy before resuming

```bash
uv sync --extra dev
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -m "not integration"
```

All four must pass; that is exactly what CI's `quality` job runs. As of the last
commit: 385 tests passing (38 integration tests deselected), 69 files
type-checked, no lint findings.

Contributors who would rather not adopt `uv` can install from the committed
`requirements.txt` / `requirements-dev.txt` instead. **Both are generated from
`uv.lock` and must be regenerated, not hand-edited, after any dependency
change** — the exact `uv export` commands are in each file's header and in
`docs/adr/0001-use-uv.md`.

The database tests are a separate gate, matching CI's `persistence` job. They
need a PostgreSQL and **truncate every table between tests**, so give them their
own database:

```bash
export TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/research_rag_test
uv run alembic upgrade head
uv run pytest -m postgres
```

`-m postgres` selects the 21 tests that need a database and leaves out the 17
that download model weights. Both sets are also marked `integration`, so neither
runs by default.

### Done

- **Day 1** — Planning docs reconciled with the locked decisions below. ADRs
  0001-0007. `uv` + Python 3.11, ruff/mypy/pytest config, folder tree,
  `core/registry.py`, GitHub Actions CI.
- **Days 2-3** — `core/parser/`: `DocumentLoader` ABC + `PdfLoader`, the
  `Document`/`Section`/`TextBlock` model, upload validation (size, page count,
  corrupted, encrypted, scanned/image-only), SHA-256 checksum dedup, metadata
  extraction, section parsing. 113 tests.
- **Day 4** — `core/chunking/`: `Chunk` model with deterministic ids, `Chunker`
  ABC, `SpanChunker` base (section isolation, exact page attribution),
  `RecursiveChunker` (registered `recursive`, the v1 default) and `FixedChunker`
  (registered `fixed`, the comparison baseline). 59 tests. Reworked 2026-08-05
  (ADR-0008): `RecursiveChunker` delegates the split decision to
  `langchain-text-splitters`' `RecursiveCharacterTextSplitter` instead of a
  hand-rolled recursive-descent splitter, recovering character offsets via
  `add_start_index` for page attribution — cut ~90 lines
  (`_atomize`/`_split_on`/`_fixed_windows` in `recursive.py`, `pack`/
  `_overlap_tail` in `chunker.py`) with all 59 tests unchanged.
- **Day 5 (part 1)** — `core/embeddings/`: `Embedder` ABC with separate
  `embed_query` / `embed_passages` (both MVP models are asymmetric),
  `EmbeddingModelSpec` holding everything that differs per checkpoint, and
  `SentenceTransformerEmbedder` with lazy thread-safe weight loading, a
  declared-vs-actual dimension check, and forced L2 normalization.
  `BgeSmallEmbedder` (registered `bge-small`, the v1 default) and
  `E5BaseEmbedder` (registered `e5-base`). 38 unit tests + 9 integration.
- **Day 5 (part 2)** — `core/retrieval/vector_store/`: `VectorStore` ABC over
  add / search / delete / count / drop, and `ChromaVectorStore` (registered
  `chromadb`) on `langchain-chroma`. The store owns its `Embedder`, which is what
  makes "never mix vectors across models" structural rather than a convention.
  Logical `{model}::{version}` names sanitized into Chroma's charset; cosine
  space; distances converted to similarities; chunk provenance round-trips out of
  metadata so a hit is citable without touching Postgres. Typed
  `document_checksums` / `sections` filters instead of a passthrough `where`
  dict. 58 unit tests, plus a reusable `KeywordEmbedder` test fake that the
  Days 8-9 retrievers will share.

- **Days 6-7** — `core/db/`: SQLAlchemy models for `paper`/`chunk`/`index_version`
  (Postgres-native — JSONB, native `paper_status` enum, `TIMESTAMPTZ`, CASCADE
  delete, CHECK constraints), Alembic with a hand-written initial migration, the
  three repositories, and a `UnitOfWork` that bundles them into one transaction
  so ingestion logic is unit-testable without a database. `core/ingestion.py`
  wires the whole Week 1 stack together. Chunk rows use the *deterministic*
  chunk id as their primary key, so Postgres and Chroma reconcile by key with no
  mapping table. 13 unit tests + 21 `postgres`-marked integration tests, plus a
  second CI job running them against a PostgreSQL 16 service container —
  **green as of Day 10**, having surfaced two test-harness defects but no schema
  defect (see "Current position").

- **Days 8-9** — `core/retrieval/`: `Retriever` ABC, `DenseRetriever`
  (registered `dense`, wraps the vector store), `BM25Retriever` (`bm25`, on
  `bm25s`, filtering via `weight_mask` so `k` survives filtering), and
  `HybridRetriever` (`hybrid`, Reciprocal Rank Fusion). Fusion is on **rank**,
  never score — cosine similarity and unbounded BM25 sums are not comparable, so
  adding them would let whichever retriever produces larger numbers win.
  52 unit tests.

- **Day 10** — `core/reranking/`: `Reranker` ABC and `CrossEncoderReranker` on
  sentence-transformers' `CrossEncoder`, with `BgeRerankerV2M3` binding the
  Apache-2.0 `BAAI/bge-reranker-v2-m3` checkpoint to the config name
  `bge-reranker-v2-m3` (ADR-0004). Scoring delegates to `CrossEncoder.rank`
  rather than `predict`-and-sort (ADR-0008) — it is the library's name for this
  exact operation and returns `corpus_id` indices, which is all the wrapping
  needed to map scores back onto the original `SearchResult` objects. The
  reranker's score **replaces** the retriever's rather than blending with it
  (different models, different scales — the same trap RRF avoids), and score
  ties preserve retrieval order, so a reranker that cannot separate two chunks
  defers rather than reshuffling. 40 unit tests + 8 integration.

### Not yet started

Everything from Day 11 onward. No LLM provider, agent layer, API, frontend, or
evaluation code exists yet — those directories are scaffolded with
docstring-only `__init__.py` files.

---

## Locked decisions

| Area | Decision |
|---|---|
| Dependency/env manager | `uv`, `uv.lock` committed (ADR-0001). `requirements*.txt` are committed too, but as *generated exports* of the lock — regenerate with `uv export`, never hand-edit |
| Python | 3.11, pinned, single version in CI |
| Build backend | `hatchling` |
| PDF loading | `pypdf` directly, behind the `DocumentLoader` interface (ADR-0003, amended) |
| Vector DB | ChromaDB only, via `langchain-chroma`, behind our own `VectorStore` ABC |
| Library-first | Default to established libraries (LangChain, LangGraph, LlamaIndex, Chroma, Pydantic, ...) over custom implementations wherever one fits; custom only for a concrete unmet requirement (ADR-0008, supersedes ADR-0003's narrower LangChain scope) |
| Validation | Pydantic at process edges; frozen dataclasses inside (ADR-0007) |
| Chunking | Recursive (via `langchain-text-splitters`' `RecursiveCharacterTextSplitter`, wrapped for page-offset attribution) only for v1. Semantic is the documented next implementation |
| Embeddings | `BAAI/bge-small-en-v1.5` (default) + `intfloat/e5-base-v2` (comparison), one shared `SentenceTransformerEmbedder` parametrized by model name and query/passage prefix |
| Reranker | `BAAI/bge-reranker-v2-m3` (Apache-2.0) via `CrossEncoder` (ADR-0004) |
| LLM provider | Provider-agnostic (ADR-0009, supersedes ADR-0002). `OllamaProvider` is the default (local, free, `llama3.2:3b` / `qwen3:1.7b`); `OpenAICompatibleProvider` covers any OpenAI Chat Completions endpoint — OpenAI, OpenRouter, vLLM, LM Studio, LocalAI, Together, Groq, Fireworks, DeepInfra, self-hosted — via `base_url`. No app code changes to switch |
| Pipeline strategy | Both `linear` and `agentic` registered and config-selectable; the comparison between them is itself an experiment (ADR-0010) |
| Agent architecture | Multi-agent on LangGraph: supervisor (routing) → research orchestrator (plan, shared state, fan-out, budget) → specialist agents (retrieval-with-self-correction, synthesis, critique). Tools are deterministic wrappers over existing `core/` modules (ADR-0010) |
| Retrieval | Dense + BM25 + Hybrid (RRF), all registered and user-selectable |
| Evaluation dataset | ~12-15 papers, thematically clustered, LLM-assisted labels with ~20% manually validated, versioned |
| Evaluation metrics (v1) | Retrieval: Recall@K, Precision@K, MRR, nDCG. Generation: Faithfulness, Answer Relevancy. Context Precision/Recall and Citation Faithfulness *scoring* are fast-follow — citation generation itself ships in v1 |
| Database | PostgreSQL only, schema deliberately Postgres-native (JSONB, native enums, `TIMESTAMPTZ`). No SQLite fallback — logic is unit-tested against fake repositories via `UnitOfWork`, and the real schema by `postgres`-marked tests in CI |
| Migrations | Alembic, URL read from `DATABASE_URL` in `alembic/env.py` rather than `alembic.ini`, so app and migrations can never target different databases |
| Registry | `register(category, name)` decorator per interface category so config strings resolve without a central if/elif chain |
| Prompt versioning | `prompts/*.yaml` (id, version, description, template) from day one; DB-backed `PromptTemplate` once Postgres exists |
| `Answer` object | Carries `text`, `citations`, `retrieved_chunks`, `reranked_chunks`, `final_prompt` — the last two are what make Faithfulness scoring possible, not logging polish |
| Async jobs | Redis + RQ behind a generic `Job` entity |
| Security | API-key auth middleware + rate limiting on LLM-calling routes; MVP-required, not deferred |
| Hosting (MVP) | Local only, Docker Compose. Cloud deployment is a recorded future phase (ADR-0005) |

Governing scope principle: **reduce implementation breadth, not product
capabilities** (ADR-0006). Every major PRD feature ships in v1; each swappable
component ships one or two implementations behind a clean interface.

---

## Schedule

### Week 1 — Foundation: ingestion through vector storage

- **Day 1** ✅ Docs, ADRs, tooling, registry, CI.
- **Days 2-3** ✅ `core/parser/` — loading, validation, metadata, sections.
- **Day 4** ✅ `core/chunking/` — recursive (default) + fixed (baseline).
- **Day 5** ✅ Embeddings (shared `SentenceTransformerEmbedder`, registered
  `bge-small` / `e5-base`). ✅ ChromaDB `VectorStore`, collections namespaced
  `{embedding_model}::{version}` logically and sanitized into Chroma's charset.
- **Days 6-7** ✅ Postgres + Alembic; `Paper`/`Chunk`/`IndexVersion` tables;
  `core/ingestion.py` persists to Postgres alongside the vector store.
  **Checkpoint met** (pending a green CI `persistence` job — see "Current
  position"): a PDF ingests end to end (validate → parse → chunk → embed →
  store in Chroma + Postgres), covered by
  `tests/integration/test_ingestion_end_to_end.py`.

### Week 2 — Retrieval, reranking, LLM providers, agent layer

- **Days 8-9** ✅ `DenseRetriever`, `BM25Retriever`, `HybridRetriever` (RRF).
- **Day 10** ✅ Reranking — `bge-reranker-v2-m3` via `CrossEncoder`.
- **Day 11** `core/llm/` — `LLMProvider` ABC (completion, streaming, structured
  output, `supports_tools`), `OllamaProvider` (startup validation: installed,
  running, model present, actionable error, never auto-download),
  `OpenAICompatibleProvider` (`base_url` + `api_key` + `model`; one class for
  OpenAI/OpenRouter/vLLM/LM Studio/LocalAI/Together/Groq/Fireworks/DeepInfra).
  Both wrap LangChain chat models so they yield a `BaseChatModel` (ADR-0009).
- **Day 12** `prompts/*.yaml` loader, `linear` pipeline strategy (retrieve →
  rerank → generate → cite) as a LangGraph graph, `Answer` dataclass,
  `RAGEngine` facade.
  **Checkpoint:** `engine.ask()` works end to end on the linear path — the
  known-good baseline the agent layer is measured against.
- **Day 13** Agent layer foundation — deterministic tools over the existing
  `core/` modules (`search_papers`, `retrieve_chunks`, `rerank`,
  `fetch_paper_metadata`), `ResearchState`, and the specialist agents:
  `RetrievalAgent` (retrieve → grade → rewrite loop), `SynthesisAgent`,
  `CritiqueAgent`.
- **Day 14** Supervisor (enum-constrained intent routing) + Research
  Orchestrator (decomposition, parallel fan-out, budget caps, partial-failure
  handling, agent-trace emission). Register `agentic` alongside `linear`.
  **Checkpoint:** the same question answerable through both strategies, with
  the agent trace persisted (ADR-0010).

### Week 3 — API, literature review, comparison, evaluation, experiments

- **Days 15-16** FastAPI skeleton — health/ready, papers upload (async via
  RQ+Redis)/list/get/chunks/delete, `POST /v1/query` with SSE streaming, API-key
  auth, rate limiting on LLM routes.
  **Checkpoint:** upload a paper and get a cited answer through the real API.
- **Day 17** Literature review via the research crew (planner → parallel
  per-paper researchers → synthesis → critique, producing summaries, common
  findings, contradictions, methodology comparison, citations) +
  `POST /v1/literature-review` (job-based). One day rather than two because the
  orchestrator and specialists already exist from Days 13-14 — the crew is
  configuration of that topology, not new machinery.
- **Day 18** Paper comparison pipeline + `POST /v1/compare`.
- **Day 19** Curate the benchmark corpus; LLM-assisted query and relevance-label
  generation; manually validate ~20%; version under `datasets/`/`benchmarks/`.
- **Days 20-21** Evaluation metrics — Recall@K/Precision@K/MRR/nDCG against the
  labeled set; Faithfulness/Answer Relevancy via LLM judge at temperature 0,
  cached by (prompt hash, model id, config hash, agent id, turn index), reported
  mean ± std over ≥3 runs.
- **Day 22** `PipelineBuilder` (YAML → `RAGEngine` via the registries) +
  `Experiment`/`Evaluation`/`PipelineConfiguration`/`Dataset`/`PromptTemplate`
  tables + `POST /v1/experiments/run`, `GET /v1/experiments/{id}/evaluation`.
  **Checkpoint:** define a config, run it as an experiment, read stored metrics
  back through the API — including `linear` vs `agentic` as a measured
  comparison, not an assumption.

### Week 4 — Frontend, Docker, hardening, docs

- **Days 23-25** Frontend — upload/browse/delete, ask + citations + retrieved-chunk
  viewer, literature review, paper comparison. Use an existing component library
  rather than bespoke design.
- **Day 26** Frontend — experiments/metrics page + agent-trace viewer (the trace
  is already persisted; this surfaces it).
- **Day 27** Docker Compose — frontend, backend, chromadb, postgres, redis; one
  command to start.
- **Day 28** README + any ADRs for non-obvious calls made mid-build.
- **Days 29-30** End-to-end hardening. Structured request-level logging if it
  has not already landed. Full user-journey smoke test by hand through the
  frontend, not just API calls. Confirm CI green. Release to `main` via the
  allowlist copy above.

**Net schedule effect of the agent layer:** ~2 days added (Days 13-14), absorbed
by compressing literature review from two days to one — the crew reuses the
orchestrator built on Day 14 — and by folding the old standalone logging day
into Days 29-30. Everything from the old Day 13 onward shifts by one day.

---

## Triage order if pace slips

Decided in advance, so it is not decided under deadline pressure. Cut in this
order; the core QA + retrieval + citation path is never cut first, because it is
the project's actual thesis.

1. Shrink the benchmark dataset further (12 → 8 papers), or reduce the repeated-run
   count for stochastic metrics below 3.
2. Simplify literature-review / comparison prompt depth (fewer structured
   sub-sections) rather than dropping either feature.
3. Frontend: functional-but-plain over polished — drop the metrics visualization
   and the agent-trace viewer (the trace is still persisted and readable via the
   API), keep a plain comparison table.
4. Rate limiting: ship a minimal fixed-window limiter. Auth stays a single static
   API key; do not add roles or scopes.
5. Structured request-level logging can slip past Day 30 without blocking a
   demoable product.
6. Reduce the agent roster before touching the topology: drop `CritiqueAgent`
   first (citations are still generated and checked deterministically), then the
   supervisor (route from the API path instead of classifying intent). Keep the
   orchestrator and `RetrievalAgent` — the self-correction loop is the part that
   actually moves the retrieval metrics.
7. **Last resort:** ship `linear` only and carry `agentic` as documented,
   partially-built future work. This is deliberately last — the multi-agent
   architecture is a headline product decision (ADR-0010), not a nice-to-have.
   It is nonetheless a *safe* cut rather than a broken one, because `linear` is
   a fully independent registered strategy and stays the known-good path
   throughout.

---

## Standing conventions

- **Workflow:** follow the five-step cycle in `CLAUDE.md` per module/feature —
  architect, implement, review, test, document.
- **Commits:** at the boundary of each coherent, test-passing unit of work;
  several per day while actively building a component.
- **Pushes:** *not* after every commit. Push only at the boundary of a finished,
  test-passing unit of work — the remote is the off-machine backup of completed
  work, not a mirror of work in progress. Never push as a reflex after
  committing; offer it and let the decision be made.
- **Definition of done for a module:** type hints, docstrings, unit tests,
  `ruff`/`mypy`/`pytest` green, and docs updated in the same commit.
- **Integration tests:** anything that downloads real model weights or calls a
  live service is marked `@pytest.mark.integration` and excluded from the default
  run, so CI stays fast. Tests needing a live PostgreSQL carry `postgres` as
  well, so CI can select them without the model-downloading ones.
- **`PROGRESS.md`:** updated with resume-friendly milestone descriptions as work
  lands.
