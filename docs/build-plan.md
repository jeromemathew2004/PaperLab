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
  core/ api/ frontend/ tests/ configs/ docker/ \
  pyproject.toml uv.lock .python-version .gitignore .gitattributes .github/
git status              # confirm nothing from the exclusion list is staged
git commit -m "Release v1"
```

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

**Last completed:** Day 5 part 1 — embeddings (`core/embeddings/`).

**Next up:** Day 5 part 2 — the ChromaDB `VectorStore`. Nothing is half-written;
`core/retrieval/vector_store/` is still a docstring-only `__init__.py`, so this
starts from a clean slate. What the design already commits you to:

- A `VectorStore` ABC over insert / search / delete / reindex
  (`system_design_document.md` §327-345), with `ChromaVectorStore` behind it via
  `langchain-chroma` — the one sanctioned LangChain dependency (ADR-0003).
- Collections namespaced `{embedding_model}::{version}`, taking
  `embedding_model` from `Embedder.name` (`bge-small`, not the Hugging Face id)
  and the width from `Embedder.dimension`, which is readable without loading
  weights — that is why the property exists.
- **Known wrinkle to resolve first:** Chroma collection names are restricted to
  `[a-zA-Z0-9][a-zA-Z0-9._-]{1,61}[a-zA-Z0-9]`, so `bge-small::v1` is *not* a
  legal name — the colons are rejected. Decide deliberately whether to keep
  `::` as the logical namespace and sanitize on the way into Chroma (recording
  the logical name in collection metadata), or to change the separator in the
  design doc. Whichever way it goes, record it, because §345 currently states
  the `::` form as the contract.
- Chunk provenance (`document_checksum`, `page_number`, `section`,
  `section_title`) rides along as Chroma metadata so a retrieved vector can be
  turned back into a citation without a Postgres round-trip.

Day 5's embedder half is done and green; the checkpoint at the end of Days 6-7
(a PDF ingesting end to end) is still the next real milestone.

### How to verify the checkout is healthy before resuming

```bash
uv sync --extra dev
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -m "not integration"
```

All four must pass; that is also exactly what CI runs. As of the last commit:
222 tests passing (9 integration tests deselected), 43 files type-checked, no
lint findings.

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
- **Day 5 (part 1)** — `core/embeddings/`: `Embedder` ABC with separate
  `embed_query` / `embed_passages` (both MVP models are asymmetric),
  `EmbeddingModelSpec` holding everything that differs per checkpoint, and
  `SentenceTransformerEmbedder` with lazy thread-safe weight loading, a
  declared-vs-actual dimension check, and forced L2 normalization.
  `BgeSmallEmbedder` (registered `bge-small`, the v1 default) and
  `E5BaseEmbedder` (registered `e5-base`). 38 unit tests + 9 integration.

### Not yet started

Everything from Day 5 part 2 onward. No vector store, retriever, reranker, LLM
provider, API, frontend, or evaluation code exists yet — those directories are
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
- **Day 5** ✅ Embeddings (shared `SentenceTransformerEmbedder`, registered
  `bge-small` / `e5-base`). ⬜ ChromaDB `VectorStore`, collections namespaced
  `{embedding_model}::{version}` — see "Current position" for the collection-name
  constraint to settle first.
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
