# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# The Four Core Principles

Think Before Coding: Do not assume or hide confusion. State assumptions explicitly, surface trade-offs, present options when facing ambiguity, and ask questions before writing code.

Simplicity First: Write the absolute minimum code required to solve the immediate problem. Avoid speculative features, unrequested configurability, or bloated abstractions.

Surgical Changes: Touch only what is required. Do not "improve" adjacent formatting, refactor working code, or do drive-by cleanups. Every changed line must trace directly to the request.

Goal-Driven Execution: Define clear success criteria and loop until verified. Transform vague prompts into verifiable tasks (like writing a test first and making it pass) so the model can work reliably on its own.

## Project State

**Build in progress on the `develop` branch.** `docs/build-plan.md` is the authoritative record of what is built, what is next, and how to verify the checkout — **read it first**, since it is kept current as work lands and this section is not a substitute for it.

As of the last update: tooling (`uv`, ruff, mypy, pytest), CI, `core/registry.py`, the full `core/parser/` ingestion module, `core/chunking/` (recursive + fixed strategies), `core/embeddings/` (`bge-small` + `e5-base`), `core/retrieval/vector_store/` (`VectorStore` ABC + `ChromaVectorStore`), `core/db/` (Paper/Chunk/IndexVersion + Alembic), `core/ingestion.py` (the end-to-end PDF → Postgres + Chroma path), `core/retrieval/` (dense, BM25, hybrid/RRF), `core/reranking/` (`Reranker` ABC + `CrossEncoderReranker`, registered `bge-reranker-v2-m3`), `core/llm/` (`LLMProvider` ABC + five registered providers, error classification, and a fallback chain), `core/generation/` (`prompts/*.yaml` loader, `Answer`/`Citation`, `PipelineStrategy` ABC + `LinearPipeline` registered `linear`), `core/engine.py` (`RAGEngine.ask()`), the full `core/agents/` layer (tools, `ResearchState`, the three specialists, the supervisor, the orchestrator, `AgenticPipeline` registered as `agentic`, and `LiteratureReviewCrew`), `core/trace.py`, `core/retrieval/corpus.py` (so `dense`/`bm25`/`hybrid` are all constructible from config), `core/jobs.py` + `core/tasks.py` (Redis/RQ), the provider layer (`ollama`, `gemini`, `openrouter`, `groq`, `openai_compatible`, plus `FallbackProvider` and error classification), and `api/` (routers, schemas, middleware, exceptions, services, dependencies, config) exist and are green. Migrations run to `0005_paper_venue`. **Metadata extraction is an evaluated subsystem (ADR-0012):** `benchmarks/metadata/v1.json` holds versioned ground truth transcribed from **10 real papers** (carrying the PDF info dict *and* page-one text, so it runs offline — the PDFs are git-ignored), `core/evaluation/metadata.py` scores title/authors/venue/year per field, and `tests/unit/evaluation/test_metadata_benchmark.py` gates regressions in the ordinary unit run. Ground truth is filled in by reading the paper, never by running the extractor, and it is **what the document states** — a paper printing only an arXiv stamp has that stamp's date as its year. Floors ratchet up, never quietly down, and `MIN_CASES` stops the corpus shrinking instead. `benchmarks/corpus-coverage.md` is the curation record for both benchmarks — read it before adding a paper; it ranks candidates by the layout each newly exercises and records why the five remaining papers are blocked (damaged text layers, not extraction logic). Verified live end to end: upload → worker → index → cited answer, both pipelines, a literature review, and a paper comparison. `core/agents/papers.py` holds the per-paper fan-out shared by `LiteratureReviewCrew` and `PaperComparisonCrew`; `core/agents/compare.py` + `POST /v1/compare` (job-based) are built. **The retrieval benchmark is built (Day 19):** `core/evaluation/benchmark.py` (dataset + loader + validation sampler), `core/evaluation/labelling.py` (TREC-pooled candidate generation across *every* retrieval strategy), `prompts/benchmark_{query,grade}.yaml`, `rag benchmark generate` / `inspect`, and `benchmarks/retrieval/v1.json` — 15 queries over 2 papers, 20% hand-validated. **Both writing and grading run on the heavy tier**, not the light one (ADR-0011 amendment): the first run's validated sample was wrong on 3 of 3 queries. The labelled set predates the full ingest, so its queries come from 2 papers while 17 are now retrievable — relabelling is the retrieval side's next step. **No metrics exist yet** — no Recall@K/MRR/nDCG or LLM judge, so nothing consumes the labelled set (Days 20-21). `experiments/` and `frontend/` are scaffolded directories with docstring-only `__init__.py` files, and `POST /v1/papers/{id}/reindex` is specified but unbuilt. `core/parser/metadata.py` now also extracts `venue`, persisted on `Paper`. **All 17 PDFs in `datasets/papers/` are indexed** (1442 chunks). Fifteen were ingested after the extraction fixes and carry correct metadata; **the two ingested first (Attention, BERT) still hold pre-fix values** — Attention's row has no title and the year 2014. Ingestion short-circuits on checksum for a `READY` paper, so refreshing them needs a delete and re-ingest until `POST /v1/papers/{id}/reindex` exists; chunk ids are deterministic, so that is safe for the retrieval labels, but it is the user's call — do not re-ingest a user's papers unprompted. Do not assume a module exists because the design docs describe it; check the tree.

Environment: `uv sync --extra dev`, then `uv run pytest -m "not integration"`. Tests that download model weights or call live services are marked `integration` and excluded from the default run. `requirements.txt` / `requirements-dev.txt` are committed for the plain-`pip` path, but they are **generated exports of `uv.lock`** — after any dependency change regenerate them with the `uv export` commands recorded in `docs/adr/0001-use-uv.md`, never hand-edit them.

**PostgreSQL is the only supported database** and the schema is deliberately Postgres-native (JSONB, native enums, `TIMESTAMPTZ`) — there is no SQLite fallback, because a fallback never used in production is a second schema to keep correct. Business logic is unit-tested against fake repositories via `core/db/unit_of_work.py`; the SQL itself is covered by tests marked **both** `integration` and `postgres`, which CI runs against a service container (`-m postgres`). They need `TEST_DATABASE_URL` (or `DATABASE_URL`) and **truncate every table between tests**, so never point them at a database you care about.

## Branch rule (`main` is not a mirror of `develop`)

All work happens on `develop`. **`main` must never contain the planning or process documents** — `CLAUDE.md`, `PROGRESS.md`, `PRD.md`, `system_design_document.md`, `implementation_plan.md`, `suggested_model_architecture.md`, or `docs/` (ADRs included). `main` today holds only `README.md` + `LICENSE`, on an orphan commit with unrelated history; at release it gains the shipped code and nothing else.

Practical consequence: **never run `git push --force origin develop:main`** or merge `develop` into `main` wholesale — both would publish every file above. The release procedure is an explicit allowlist copy, written out in `docs/build-plan.md` § Branches. Anything on `main` that needs to reference a doc links to it on `develop` via a `../../blob/develop/…` URL.

## The Three Planning Documents

Read all three before writing code — each answers a different question, and they are kept in sync with each other (see "Single source of truth" below):

- **`PRD.md`** — what the product is and why. §5a "MVP Scope Lock" is the most important section: it defines which single option per swappable component (chunker, embedding model, vector DB, LLM pair, retriever, reranker) is actually built and tuned for v1, versus what stays interface-compatible but unbuilt until post-MVP. Also defines the quantified success targets (§12) that any retrieval/generation change should be measured against.
- **`system_design_document.md`** — the architecture: tech stack, component responsibilities, data flow, database schema, and the canonical API contract (§7). This is the technical source of truth once implementation starts.
- **`implementation_plan.md`** — the phased build order (Phase 1–8) and the MVP completion checklist. Development is **core-first**: the RAG engine is built and tested as a standalone Python package (Phase 1–3) _before_ the REST API (Phase 4), frontend (Phase 5), production hardening (Phase 6), or Docker packaging (Phase 7) exist. Don't jump ahead to API/frontend work if the core engine phase isn't done.

### Single source of truth (avoid re-introducing drift)

The API endpoint contract lives in exactly one place: `system_design_document.md` §7. `implementation_plan.md` Phase 4 intentionally references that section instead of re-listing endpoints — once FastAPI exists, its auto-generated OpenAPI spec (`/docs`) becomes the real ground truth and §7 should be kept in sync with it, not duplicated a third time. Similarly, the folder structure in `system_design_document.md` §9 and the top of `implementation_plan.md` must stay identical (`core/{parser,chunking,embeddings,retrieval,reranking,db,llm,agents,generation,evaluation}` + `core/engine.py` + `core/services.py` + `core/ingestion.py`, `alembic/`, `api/`, `cli/`, `frontend/`, `experiments/`, `configs/`, `prompts/`, `datasets/`, `benchmarks/`, `docker/`, `docs/`, `tests/`, `.github/workflows/`) — if you change one, update the other (and this line).

## Architecture Summary

- **Library-first (ADR-0008):** default to established, popular libraries — LangChain, LangGraph, LlamaIndex, ChromaDB, Pydantic, `pypdf`, `sentence-transformers`, crewAI, mcp — for anything they already do well, rather than custom-implementing it. Shorter code built from a library the user already knows beats longer bespoke code doing the same job, even when the bespoke version is already correct and tested. Write custom logic only when a library can't meet a concrete project requirement (a data contract, a license, an output shape the pipeline depends on) — and even then prefer wrapping/post-processing the library's output over reimplementing its algorithm, documenting the specific gap in the module docstring or a new ADR. This supersedes ADR-0003's original narrow LangChain scope (Chroma adapter only): LangChain/LangGraph packages may now be used anywhere they fit, e.g. `langchain-text-splitters` inside `core/chunking/recursive.py`. **Caveat — one library per job:** "prefer libraries" does not mean "add every listed library." Agent orchestration is settled on LangGraph (ADR-0010); do not add crewAI or a second agent framework alongside it, since running two frameworks for the same job costs exactly the readability this principle exists to protect. The same applies elsewhere: LlamaIndex and MCP are listed as preferred _should a need arise they uniquely fit_, not as things to introduce where LangChain/LangGraph already cover the ground.
- **Stack:** Python + FastAPI backend, React/Next.js/TypeScript/Tailwind frontend, LangGraph for both query/generation strategies — none of it built yet, scheduled Days 11-14 per `docs/build-plan.md`. PDF loading uses `pypdf` directly regardless of LangChain scope — `langchain-community`'s loader is sunset upstream; see `docs/adr/0003-langchain-scope.md`. Pydantic validates data at process edges (config/prompt YAML, LLM structured output, API payloads, settings); internal pipeline types are frozen dataclasses (`docs/adr/0007-pydantic-at-the-edges.md`).
- **Multi-agent architecture (ADR-0010):** the query layer is a multi-agent system on LangGraph in three layers — a **supervisor** (intent routing only, enum-constrained structured output, no tools), a **research orchestrator** (task decomposition, the shared `ResearchState`, parallel fan-out, per-run budget caps, partial-failure handling, agent-trace emission), and stateless **specialist agents** (`RetrievalAgent` with a retrieve→grade→rewrite self-correction loop, `SynthesisAgent`, `CritiqueAgent`). Agent tools are deterministic non-LLM wrappers over the existing `core/` modules, so the agent layer sits _on top of_ the retrieval engine and never replaces it. **Both `linear` and `agentic` ship as registered, config-selectable pipeline strategies** — keeping the linear path is what lets the evaluation harness measure whether agents actually help, and keeps a known-good fallback. Agent non-determinism is bounded, not accepted: temperature 0 everywhere, cache key extended with `(agent id, turn index)`, full trace persisted on the `Answer`/`Job` record, hard budget caps. This reverses the "Agentic RAG" non-goal that `PRD.md` §5 originally carried.
- **LLM providers are provider-agnostic (ADR-0009, supersedes ADR-0002):** `OllamaProvider` is the default (local, no API key, zero metered cost — an untouched checkout still runs free), and `OpenAICompatibleProvider` is written against the OpenAI Chat Completions _wire protocol_ rather than a vendor, so one class covers OpenAI, OpenRouter, vLLM, LM Studio, LocalAI, Together AI, Groq, Fireworks AI, DeepInfra, and any self-hosted OpenAI-compatible endpoint via `base_url` + `api_key` + `model`. Switching backends is a config edit, never an application code change. Both wrap LangChain chat models so they yield a `BaseChatModel` — the type LangGraph's agent constructors consume. `supports_tools` is a real capability flag the orchestrator branches on, not documentation.
- **Local-first tiered inference (ADR-0011, refines ADR-0009):** a pipeline can run on two providers chosen by role. The **light tier** (`LLM_PROVIDER`, local Ollama by default) does retrieval grading and query rewriting — up to nine of the ~13 model calls an agentic question makes, and measured 3/3 on labelled cases, identical to cloud. The **heavy tier** (`LLM_HEAVY_PROVIDER`, optional and unset by default) does intent routing, planning, synthesis and critique, the roles where a 3B model measurably fails (6/8 on routing; a 164-character answer with one citation against five). Unset heavy means one provider serves everything and the two tiers are literally the same object, so the zero-cost default path is unchanged. Both tiers share `LLM_FALLBACKS`. Because this is wiring rather than behaviour — getting it backwards would be more expensive *and* worse while still answering plausibly — it is pinned by `tests/unit/test_provider_tiers.py`.
- **MVP-locked defaults** (everything else is interface-compatible but not the tuned/tested path until post-MVP — see `PRD.md` §5a): `bge-small-en-v1.5` embeddings (default) + `e5-base-v2` (comparison), ChromaDB only, Ollama as the _default_ LLM provider with any OpenAI-compatible endpoint available by config (see the provider bullet above — Claude/Gemini still need native-SDK providers and stay post-MVP), recursive chunking only (semantic is the next implementation to add), one real reranker (`bge-reranker-v2-m3`, Apache-2.0 — swapped in for Jina's reranker, which is CC-BY-NC-4.0/non-commercial-only). Dense + BM25 + Hybrid retrieval are **all** in MVP — retrieval-strategy comparison is the project's actual thesis, unlike embedding/vector-DB breadth. Governing principle: reduce implementation breadth per component, not product capabilities — every major PRD feature (QA, evaluation harness, literature review, paper comparison) ships in v1.
- **Async jobs:** Redis + RQ back a generic `Job` entity for anything long-running (ingestion/indexing, experiment runs, literature review generation, evaluation runs). These endpoints return a job id and are polled via `GET /v1/jobs/{id}`; `/v1/query` is the one synchronous(-ish) endpoint and supports SSE streaming.
- **Embedding/index versioning:** vector store collections are namespaced `{embedding_model}::{version}`. Switching embedding models must go through an explicit reindex operation (`POST /v1/papers/{id}/reindex`) — never silently reuse vectors from a different model.
- **Evaluation:** retrieval metrics (Recall@K, Precision@K, MRR, nDCG) depend on a versioned, curated benchmark dataset (`PRD.md` §8, `implementation_plan.md` Phase 2) — these metrics are meaningless without it, so don't implement scoring code that assumes ground truth exists elsewhere. LLM-judge metrics (Faithfulness, Context Precision/Recall, Answer Relevance, Citation Faithfulness) must be called at temperature 0, cached by `(prompt hash, model id, config hash)`, and reported as mean ± std over ≥3 runs — this reproducibility requirement is load-bearing for the project's stated thesis, not a nice-to-have.
- **Experiment/Evaluation relationship:** an Experiment is a pipeline-config run; Evaluation is the metrics attached to that run (1:1). `GET /v1/experiments/{id}/evaluation` is the normal path — the standalone `POST /v1/evaluate` exists only for ad-hoc debugging of a single Q&A pair outside an experiment.
- **Security is in-scope for MVP, not deferred:** API-key auth middleware on all endpoints, upload validation (size/type/filename, checksum dedup), rate limiting on LLM-calling routes, and treating retrieved chunk content as untrusted data in prompts (never as instructions).
- **Database:** PostgreSQL (required, not optional) for Paper/Chunk/Citation/IndexVersion/Query/Experiment/Evaluation/Job tables — see `system_design_document.md` §8 for the full schema. Redis (required) backs the job queue.

## CI

`.github/workflows/ci.yml` runs on every push and PR to `main`/`master`/`develop`. The `quality` job runs `ruff check`, `ruff format --check`, `mypy`, then `pytest -m "not integration"` — run all four locally before committing, they are the definition of done for any module. A second `persistence` job spins up a PostgreSQL 16 service container, applies and reverses the migrations, and runs `pytest -m postgres`; that job is the only place the real schema is exercised, so a change to `core/db/` or a migration is not verified until CI is green.

The evaluation-regression gate is stubbed in comments in that workflow and gets enabled once the Phase 2 benchmark dataset and `benchmarks/baseline.json` exist: a PR then fails if retrieval (nDCG@10) or generation (Faithfulness) regresses beyond a defined threshold. Treat new core-engine code as needing to pass lint/type-check/tests from the start, not as an afterthought.

# Development Workflow

For every implementation task, follow this workflow. Apply it per module/feature (e.g. "PDF ingestion", "hybrid retriever", "literature review pipeline"), not per file or per function — and execute all five steps yourself in sequence rather than dispatching each to a separate agent. Given the project's 30-day build target, treat Steps 1 and 3 as a focused pass (a few minutes of explicit architecture/review thinking), not a full standalone deliverable in their own right.

## Step 1 — Software Architect

Before writing code:

- Review the existing architecture.
- Ensure the new feature fits the modular design.
- Suggest interface changes if necessary.
- Avoid unnecessary abstractions.

Do not write implementation code.

---

## Step 2 — Backend / AI Engineer

Implement the feature.

Requirements:

- Follow the architecture.
- Keep modules loosely coupled.
- Add type hints.
- Add docstrings.
- Follow SOLID principles.

---

## Step 3 — Code Reviewer

Review the implementation.

Check:

- Bugs
- Edge cases
- Security
- Performance
- Code duplication
- Maintainability
- Simplicity

Suggest improvements before continuing.

---

## Step 4 — Test Engineer

Write:

- Unit tests
- Integration tests
- Edge case tests

---

## Step 5 — Documentation Engineer

Update:

- README
- ADRs
- API docs
- Architecture docs

Every feature should leave the repository in a releasable state.
