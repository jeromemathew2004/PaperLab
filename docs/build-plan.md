# 30-Day Build Plan

The day-by-day schedule for the initial full-scope MVP. `implementation_plan.md`
defines *what* each phase contains and in what dependency order; this file maps
those phases onto calendar days and records the current position.

## Branches

- **`develop`** — every development commit lands here, and it is pushed to GitHub
  as the working branch (off-machine backup). This is the source of truth for the
  build.
- **`main`** — the repository's default branch and public landing page. It holds
  **only `README.md` and `LICENSE`**, on an orphan commit with no shared history
  with `develop`. It is deliberately not a snapshot of the build.

**Filling in `main` at release time** is therefore not a normal merge — the two
branches have unrelated histories. Use whichever the situation calls for:

```bash
# Option A: main becomes the release state outright (simplest)
git push --force origin develop:main

# Option B: preserve main's existing commit and merge on top
git checkout main && git merge develop --allow-unrelated-histories
```

Do not do either until the full feature set is usable end to end.

---

## Current position

**Last completed:** Day 4 — chunking (`core/chunking/`).

**Next up:** Day 5 — embeddings (shared `SentenceTransformerEmbedder`) and the
Chroma `VectorStore`.

### How to verify the checkout is healthy before resuming

```bash
uv sync --extra dev
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -m "not integration"
```

All four must pass; that is also exactly what CI runs. As of the last commit:
184 tests, 39 files type-checked, no lint findings.

### Done

- **Day 1** — Planning docs reconciled with the locked decisions below. ADRs
  0001-0007. `uv` + Python 3.11, ruff/mypy/pytest config, folder tree,
  `core/registry.py`, GitHub Actions CI.
- **Days 2-3** — `core/parser/`: `DocumentLoader` ABC + `PdfLoader`, the
  `Document`/`Section`/`TextBlock` model, upload validation (size, page count,
  corrupted, encrypted, scanned/image-only), SHA-256 checksum dedup, metadata
  extraction, section parsing. 113 tests.
- **Day 4** — `core/chunking/`: `Chunk` model with deterministic ids, `Chunker`
  ABC, `SpanChunker` base (section isolation, overlap packing, exact page
  attribution), `RecursiveChunker` (registered `recursive`, the v1 default) and
  `FixedChunker` (registered `fixed`, the comparison baseline). 59 tests.

### Not yet started

Everything from Day 5 onward. No embedder, vector store, retriever, reranker,
LLM provider, API, frontend, or evaluation code exists yet — the directories are
scaffolded with docstring-only `__init__.py` files.

---

## Locked decisions

| Area | Decision |
|---|---|
| Dependency/env manager | `uv`, `uv.lock` committed (ADR-0001) |
| Python | 3.11, pinned, single version in CI |
| Build backend | `hatchling` |
| PDF loading | `pypdf` directly, behind the `DocumentLoader` interface (ADR-0003, amended) |
| Vector DB | ChromaDB only, via `langchain-chroma`, behind our own `VectorStore` ABC |
| LangChain scope | Chroma adapter only. Everything else is LangChain-free (ADR-0003) |
| Validation | Pydantic at process edges; frozen dataclasses inside (ADR-0007) |
| Chunking | Recursive only for v1. Semantic is the documented next implementation |
| Embeddings | `BAAI/bge-small-en-v1.5` (default) + `intfloat/e5-base-v2` (comparison), one shared `SentenceTransformerEmbedder` parametrized by model name and query/passage prefix |
| Reranker | `BAAI/bge-reranker-v2-m3` (Apache-2.0) via `CrossEncoder` (ADR-0004) |
| LLM provider | Ollama only — `llama3.2:3b` (default), `qwen3:1.7b` (comparison). No metered inference in v1 (ADR-0002) |
| Retrieval | Dense + BM25 + Hybrid (RRF), all registered and user-selectable |
| Evaluation dataset | ~12-15 papers, thematically clustered, LLM-assisted labels with ~20% manually validated, versioned |
| Evaluation metrics (v1) | Retrieval: Recall@K, Precision@K, MRR, nDCG. Generation: Faithfulness, Answer Relevancy. Context Precision/Recall and Citation Faithfulness *scoring* are fast-follow — citation generation itself ships in v1 |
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
- **Day 5** Embeddings (shared `SentenceTransformerEmbedder`, registered
  `bge-small` / `e5-base`) + ChromaDB `VectorStore`, collections namespaced
  `{embedding_model}::{version}`.
- **Days 6-7** Postgres + Alembic; `Paper`/`Chunk`/`IndexVersion` tables; wire
  ingestion to persist there alongside the vector store.
  **Checkpoint:** a PDF ingests end to end (validate → parse → chunk → embed →
  store in Chroma + Postgres) from a script.

### Week 2 — Retrieval, reranking, QA generation, thin API

- **Days 8-9** `DenseRetriever`, `BM25Retriever`, `HybridRetriever` (RRF).
- **Day 10** Reranking — `bge-reranker-v2-m3` via `CrossEncoder`.
- **Days 11-12** `OllamaProvider` (incl. startup validation: Ollama installed,
  running, model present, actionable error, never auto-download), `prompts/*.yaml`
  loader, QA LangGraph pipeline (retrieve → rerank → generate → cite), `Answer`
  dataclass, `RAGEngine` facade.
  **Checkpoint:** `engine.ask()` works end to end.
- **Days 13-14** FastAPI skeleton — health/ready, papers upload (async via
  RQ+Redis)/list/get/chunks/delete, `POST /v1/query` with SSE streaming, API-key
  auth, rate limiting on LLM routes.
  **Checkpoint:** upload a paper and get a cited answer through the real API.

### Week 3 — Literature review, comparison, evaluation, experiments

- **Days 15-16** Literature review generation (multi-paper synthesis: summaries,
  common findings, contradictions, methodology comparison, citations) +
  `POST /v1/literature-review` (job-based).
- **Day 17** Paper comparison pipeline + `POST /v1/compare`.
- **Day 18** Curate the benchmark corpus; LLM-assisted query and relevance-label
  generation; manually validate ~20%; version under `datasets/`/`benchmarks/`.
- **Days 19-20** Evaluation metrics — Recall@K/Precision@K/MRR/nDCG against the
  labeled set; Faithfulness/Answer Relevancy via LLM judge at temperature 0,
  cached by (prompt hash, model id, config hash), reported mean ± std over ≥3 runs.
- **Day 21** `PipelineBuilder` (YAML → `RAGEngine` via the registries) +
  `Experiment`/`Evaluation`/`PipelineConfiguration`/`Dataset`/`PromptTemplate`
  tables + `POST /v1/experiments/run`, `GET /v1/experiments/{id}/evaluation`.
  **Checkpoint:** define a config, run it as an experiment, read stored metrics
  back through the API.

### Week 4 — Frontend, Docker, hardening, docs

- **Days 22-24** Frontend — upload/browse/delete, ask + citations + retrieved-chunk
  viewer, literature review, paper comparison. Use an existing component library
  rather than bespoke design.
- **Day 25** Frontend — experiments/metrics page.
- **Day 26** Docker Compose — frontend, backend, chromadb, postgres, redis; one
  command to start.
- **Day 27** Structured request-level logging (query, retrieved chunks, reranked
  chunks, final prompt, answer, citations, latencies, errors).
- **Day 28** README + any ADRs for non-obvious calls made mid-build.
- **Days 29-30** End-to-end hardening. Full user-journey smoke test by hand
  through the frontend, not just API calls. Confirm CI green. Merge `develop`
  → `main`.

---

## Triage order if pace slips

Decided in advance, so it is not decided under deadline pressure. Cut in this
order; the core QA + retrieval + citation path is never cut first, because it is
the project's actual thesis.

1. Shrink the benchmark dataset further (12 → 8 papers), or reduce the repeated-run
   count for stochastic metrics below 3.
2. Simplify literature-review / comparison prompt depth (fewer structured
   sub-sections) rather than dropping either feature.
3. Frontend: functional-but-plain over polished — drop the metrics visualization,
   keep a plain comparison table.
4. Rate limiting: ship a minimal fixed-window limiter. Auth stays a single static
   API key; do not add roles or scopes.
5. Structured request-level logging (Day 27) can slip past Day 30 without
   blocking a demoable product.

---

## Standing conventions

- **Workflow:** follow the five-step cycle in `CLAUDE.md` per module/feature —
  architect, implement, review, test, document.
- **Commits:** at the boundary of each coherent, test-passing unit of work;
  several per day while actively building a component.
- **Definition of done for a module:** type hints, docstrings, unit tests,
  `ruff`/`mypy`/`pytest` green, and docs updated in the same commit.
- **Integration tests:** anything that downloads real model weights or calls a
  live service is marked `@pytest.mark.integration` and excluded from the default
  run, so CI stays fast.
- **`PROGRESS.md`:** updated with resume-friendly milestone descriptions as work
  lands.
