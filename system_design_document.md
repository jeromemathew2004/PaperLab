# System Design Document

# Research Paper RAG Platform with Evaluation Harness

**Version:** 0.1  
**Status:** Draft

---

# 1. Overview

This document describes the high-level architecture, technologies, major components, and data flow for the Research Paper RAG Platform.

The system is designed as a **modular, extensible RAG platform** where each component can be independently replaced without affecting the rest of the application.

---

# 2. System Objectives

The architecture should:

- Be modular
- Be easily extensible
- Support experimentation
- Allow interchangeable AI components
- Support multiple LLM providers
- Support multiple vector databases
- Be easy to deploy locally using Docker

---

# 3. High-Level Architecture

```
                User
                  │
                  ▼
         React / Next.js Frontend
                  │
                  ▼
            FastAPI Backend
                  │
                  ▼
         Job Queue (Redis + RQ)
                  │
      ┌───────────┼────────────┐
      ▼           ▼            ▼
 Document      Retrieval    Evaluation
 Pipeline       Pipeline      Pipeline
      │           │            │
      │           ▼            │
      │   ┌───────────────┐    │   pipeline strategy is config-selectable
      │   │ linear │ agentic│   │   (see §5 Agent Layer, ADR-0010)
      │   └───┬───────┬────┘    │
      │       │       ▼         │
      │       │  ┌──────────────────────┐
      │       │  │      SUPERVISOR      │  routes to a capability
      │       │  └──────────┬───────────┘
      │       │             ▼
      │       │  ┌──────────────────────┐
      │       │  │ RESEARCH ORCHESTRATOR│  plan · state · fan-out
      │       │  └──────────┬───────────┘  budget · aggregation
      │       │      ┌──────┼──────┐
      │       │      ▼      ▼      ▼
      │       │  Retrieval Synth Critique   specialist agents
      │       │      └──────┼──────┘
      │       └─────────────┤
      └───────────┬─────────┘
                  ▼
          Vector Database
                  │
                  ▼
           Embedding Models
                  │
                  ▼
         LLM Provider (interface)
                  │
        ┌─────────┴──────────┐
        ▼                    ▼
     Ollama          OpenAI-compatible
   (default,          (OpenAI · OpenRouter · vLLM
    local, free)       LM Studio · LocalAI · Together
                       Groq · Fireworks · DeepInfra
                       · any self-hosted endpoint)


        CI Pipeline (GitHub Actions)
                  │
                  ▼
   Lint → Type-check → Unit Tests → Evaluation
   Regression Gate (vs. benchmarks/baseline.json)
```

---

# 4. Technology Stack

## Frontend

Purpose

- User Interface
- Dashboard
- Paper Management
- Experiment Visualization

Technology

- React
- Next.js
- Tailwind CSS
- TypeScript

---

## Backend

Purpose

- API
- Business Logic
- RAG Pipeline
- Evaluation Pipeline

Technology

- Python
- FastAPI

---

## AI Framework

Purpose

Pipeline orchestration

Technology

- LangChain — vector store adapter (`langchain-chroma`) only. PDF loading uses `pypdf` directly; `langchain-community` is sunset upstream (see `docs/adr/0003-langchain-scope.md`).
- Pydantic — validation at process edges only: configuration/prompt YAML, LLM structured output, API request/response models, settings. Internal pipeline types (`Document`, `Chunk`, `Answer`) are frozen dataclasses (see `docs/adr/0007-pydantic-at-the-edges.md`).
- LangGraph — orchestrates both query/generation strategies as explicit graphs: the `linear` pipeline (retrieve → rerank → generate → cite) and the `agentic` multi-agent topology (supervisor → research orchestrator → specialist agents). `langgraph-prebuilt` supplies the agent and handoff constructors. Keeping pipeline steps as graph nodes is what makes them swappable, inspectable, and traceable — see §5 Agent Layer and `docs/adr/0010-multi-agent-architecture.md`

---

## Task Queue

Purpose

Run long-running operations (ingestion/indexing, experiment runs, literature review generation, evaluation runs) asynchronously so API requests don't block or time out.

Technology

- Redis
- RQ

---

## Embedding Models

MVP

- `BAAI/bge-small-en-v1.5` (tuned default)
- `intfloat/e5-base-v2` (comparison option, proves the interface is swappable — see `PRD.md` §5a)

Both load through one shared sentence-transformers-based embedder class, parametrized by model name and query/passage instruction-prefix template (both BGE and E5 need an asymmetric prefix).

Future (post-MVP, interface-compatible)

- Jina
- Larger BGE checkpoints (base/large)
- OpenAI
- Granite
- Nomic

---

## Vector Database

MVP

- ChromaDB

Future (post-MVP, interface-compatible)

- FAISS
- Qdrant
- Milvus
- Pinecone

---

## LLM Providers

Provider-agnostic by design — see `docs/adr/0009-provider-agnostic-inference.md`. Two implementations ship in v1 behind one `LLMProvider` interface:

- **`OllamaProvider`** — the **default**. Local, no API key, zero metered cost, so an untouched checkout runs for free. Models `llama3.2:3b` (default) and `qwen3:1.7b` (comparison).
- **`OpenAICompatibleProvider`** — written against the OpenAI Chat Completions *wire protocol*, not a vendor, so one class serves every backend exposing that interface: OpenAI, OpenRouter, vLLM, LM Studio, LocalAI, Together AI, Groq, Fireworks AI, DeepInfra, and any self-hosted OpenAI-compatible server. Selected entirely by `base_url` + `api_key` + `model`.

The application therefore runs fully locally, on a free cloud tier, on a self-hosted inference server, or on a commercial API **without any application code change** — switching is a config edit.

Interface surface: completion, streaming, Pydantic-validated structured output, and a `supports_tools` capability flag. The flag is load-bearing rather than informational — not every model/endpoint implements tool calling, and the agent orchestrator uses it to choose between real tool calling and constrained structured-output routing instead of failing against a backend that silently ignores a `tools` payload.

Per ADR-0008 (library-first), these wrap `langchain-ollama`'s `ChatOllama` and `langchain-openai`'s `ChatOpenAI` (which already accepts an arbitrary `base_url`) rather than hand-rolled HTTP clients. Both yield a LangChain `BaseChatModel`, which is exactly what LangGraph's agent constructors consume.

Cost guardrails, since metered endpoints are now reachable: Ollama stays the default in `configs/default.yaml`; API keys come from environment variables only; per-run token/call budgets are enforced by the orchestrator; rate limiting on LLM-calling routes (§13) already applies; and the resolved provider + model id is part of the evaluation config hash, so metrics are never silently compared across backends.

Future (post-MVP, interface-compatible)

- Anthropic (Claude) and Google Gemini — native SDK providers. Neither speaks the OpenAI Chat Completions protocol natively, so each needs its own `LLMProvider` implementation rather than a `base_url` change.

---

## Evaluation

- RAGAS
- DeepEval

---

## Deployment

- Docker
- Docker Compose

Future

- Kubernetes

---

# 5. Core Components

---

## Job Queue / Async Task Module

Responsibilities

Run long-running work outside the request/response cycle: document ingestion/indexing, experiment execution, literature review generation, and evaluation runs.

Operations

- Enqueue job
- Report job status (queued / running / succeeded / failed)
- Store job result reference

Technology

Redis + RQ (see §4 Technology Stack)

---

## Security Middleware

Responsibilities

- Validate uploads (file size/type, filename sanitization)
- Enforce API-key authentication on all endpoints
- Rate limit LLM-calling endpoints
- Treat retrieved chunk content as untrusted data in prompts, never as instructions

---

## Document Ingestion Module

Responsibilities

- Upload PDFs
- Validate files
- Store papers
- Trigger parsing

Input

PDF

Output

Parsed document

---

## Metadata Extraction Module

Extract

- Title
- Authors
- Abstract
- Keywords
- DOI
- Publication Year

Output

Paper Metadata

---

## Parser

Responsibilities

Extract

- Abstract
- Introduction
- Methodology
- Results
- Discussion
- Conclusion

Output

Structured document

---

## Chunking Module

Responsibilities

Split documents.

Strategies

MVP: Recursive (sole tuned default for v1 — see `PRD.md` §5a "reduce implementation breadth" principle). Fixed remains a trivial fallback.

Future (next implementation to add, ahead of Parent Child / Sliding Window)

- Semantic
- Parent Child
- Sliding Window

Output

Chunks

---

## Embedding Module

Responsibilities

Generate embeddings.

Input

Chunks

Output

Vector embeddings

---

## Vector Store

Responsibilities

Store

- Embeddings
- Metadata
- Chunk references

Operations

- Insert
- Search
- Delete
- Update
- Reindex (rebuild a collection under a new embedding model/version)

Collections are namespaced `{embedding_model}::{version}`. Switching the embedding model for a corpus requires an explicit reindex operation — vectors from different models are never mixed or silently reused.

**Logical vs. physical collection names.** `{embedding_model}::{version}` is the *logical* name and stays the contract everywhere it is surfaced — API responses, `IndexVersion` rows, logs. ChromaDB, however, restricts collection names to 3–512 characters from `[a-zA-Z0-9._-]` starting and ending alphanumeric, so `bge-small::v1` is rejected outright. `core/retrieval/vector_store/base.py` therefore maps each illegal character to `_` on the way into Chroma (`bge-small::v1` → `bge-small__v1`) and records the logical name in the collection's metadata so the mapping stays inspectable.

Sanitizing at the backend boundary — rather than changing the separator in this document — keeps one backend's charset limits from dictating a cross-cutting naming contract that Qdrant or FAISS would constrain differently. The invariant that matters is preserved either way: distinct logical names always produce distinct physical names, so two embedding models can never land in one collection.

**Scores.** Collections are created with cosine space (`hnsw:space`), since both MVP embedders L2-normalize. Chroma reports *distance*; the store converts to similarity (`1 - distance`) so every retriever and the RRF fusion sorts descending without knowing which backend produced the number.

---

## Retrieval Module

Responsibilities

Retrieve relevant chunks.

Supported methods

- Dense
- BM25
- Hybrid

Future

- Multi-query Retrieval
- Parent Child Retrieval

---

## Reranking Module

Responsibilities

Improve retrieved results.

MVP model

- `BAAI/bge-reranker-v2-m3` (Apache-2.0) via `sentence-transformers`' `CrossEncoder` — one real reranker is in scope for v1, not a passthrough stub, since reranking directly feeds the retrieval-quality experiments this project is built around. Jina's reranker was evaluated but is CC-BY-NC-4.0 (non-commercial-only); a permissively-licensed default was chosen instead so the project stays commercial-use-safe.

Future models

- Jina Reranker
- Additional reranker models

---

## Generation Module

Responsibilities

Generate

- Answers
- Literature reviews
- Paper comparisons
- Summaries

Invoked either directly by the `linear` pipeline strategy, or as a tool/node by the agent layer below.

---

## Agent Layer

Responsibilities

Run the `agentic` pipeline strategy: decide *what* a request needs, plan *how* to produce it, and execute that plan across specialist agents. Built on LangGraph — see `docs/adr/0010-multi-agent-architecture.md`.

Three layers, with deliberately separated concerns:

**Supervisor** — routing only. Classifies intent and dispatches to a capability (QA / literature review / comparison). No tools; constrained to a fixed enum via structured output, so a small model can do it reliably. Bypassed when the API route already declares intent (`POST /v1/literature-review` knows what it is); only free-form `POST /v1/query` needs it.

**Research Orchestrator** — owns execution. This is the layer that makes the system more than a router:

- decomposes a request into sub-tasks
- holds the shared `ResearchState` every agent reads and writes
- fans specialist agents out in parallel (one per paper or per theme for a literature review)
- enforces per-run budget (max agent turns, max tool calls, max wall-clock)
- handles partial failure — one failed researcher yields a review with a noted gap, not a failed job
- aggregates results and emits the agent trace

Keeping planning and state here rather than inside the agents is what lets specialists stay stateless and composable.

**Specialist agents** — one job each, no shared state of their own:

- `RetrievalAgent` — self-correcting loop: retrieve → grade the chunks → rewrite the query and re-retrieve when they're weak
- `SynthesisAgent` — graded chunks → prose with inline citations
- `CritiqueAgent` — verifies every claim maps to a real retrieved chunk; flags unsupported ones

**Tools** are deterministic and non-LLM — `search_papers`, `retrieve_chunks`, `rerank`, `fetch_paper_metadata` are thin wrappers over the existing `core/` modules. The agent layer sits *on top of* the retrieval engine and never replaces it, so `core/retrieval/` and `core/reranking/` stay independently testable and independently benchmarked.

Reproducibility (see §15 and `PRD.md` §8):

- all agent LLM calls at temperature 0
- cache key extended from `(prompt hash, model id, config hash)` to also carry `(agent id, turn index)`
- a full **agent trace** — every node entered, tool call, prompt, response — persisted on the `Answer` / `Job` record. This is the agentic analogue of the `final_prompt` requirement; without it, Faithfulness scoring over a multi-turn run is not computable
- budget caps bound both cost and variance, making a runaway loop a bounded failure

---

## Citation Module

Responsibilities

Attach citations.

Support

- Inline citations
- Reference list

---

## Evaluation Module

Responsibilities

Calculate metrics.

Retrieval

- Recall@K
- Precision@K
- MRR
- nDCG

Generation

- Faithfulness
- Context Precision
- Context Recall
- Answer Relevance
- Citation Faithfulness/Precision

Performance

- Latency
- Token Usage
- Retrieval Time

Dependencies

- Requires the versioned benchmark dataset (ground-truth queries + relevance labels) — see Implementation Plan Phase 2
- LLM-judge calls pinned to temperature 0 and cached by (prompt hash, model id, config hash)
- Stochastic metrics reported as mean ± std over ≥3 repeated runs

---

## Experiment Module

Responsibilities

Run experiments.

Store

- Configuration
- Metrics
- Outputs

Compare previous experiments.

---

## Dashboard

Responsibilities

Display

- Uploaded papers
- Search history
- Experiments
- Evaluation metrics
- Retrieval statistics

---

# 6. Data Flow

## Upload Pipeline

```
Upload PDF

↓

Extract Metadata

↓

Parse Document

↓

Chunk Document

↓

Generate Embeddings

↓

Store in Vector Database
```

---

## Query Pipeline

Two registered strategies, selected by config (`pipeline: linear` / `pipeline: agentic`). Both ship in v1 — keeping both is what lets the evaluation harness *measure* whether the agent layer beats the deterministic pipeline rather than assuming it, and keeps a known-good path if the agent layer regresses.

### `pipeline: linear`

```
User Query

↓

Embedding Generation

↓

Vector Search

↓

Retrieve Chunks

↓

Rerank

↓

LLM

↓

Generate Answer

↓

Attach Citations

↓

Display Result
```

### `pipeline: agentic`

```
User Query

↓

Supervisor  ── classify intent ──►  QA │ Literature Review │ Comparison

↓

Research Orchestrator
  · decompose into sub-tasks
  · initialise shared ResearchState
  · allocate budget (turns / tool calls / wall-clock)

↓

┌─────────────── parallel fan-out ───────────────┐
│                                                │
▼                                                ▼
RetrievalAgent (per paper / per theme)      RetrievalAgent
  retrieve ──► grade chunks                    ...
      ▲             │
      │      weak   │ good
      └── rewrite ◄─┤
                    ▼
              graded chunks
└────────────────────┬───────────────────────────┘
                     ▼
              SynthesisAgent  ── prose + inline citations

                     ↓

              CritiqueAgent  ── every claim ↔ real chunk?
                     │
        unsupported  │  passes
              ┌──────┴──────┐
              ▼             ▼
        back to Synthesis   Attach Citations
        (within budget)           ↓
                            Agent trace persisted
                                  ↓
                            Display Result
```

Every LLM call above runs at temperature 0 and is cached by `(prompt hash, model id, config hash, agent id, turn index)`. The full trace is persisted on the `Answer` / `Job` record — required for Faithfulness scoring over a multi-turn run.

---

## Evaluation Pipeline

```
User Query

↓

Run RAG Pipeline

↓

Collect Metrics

↓

Store Metrics

↓

Update Dashboard
```

---

# 7. API Design

This section is the canonical API contract. `implementation_plan.md` references this section rather than re-listing endpoints. Once implemented, the FastAPI auto-generated OpenAPI spec (`/docs`) becomes the actual ground truth; this section should stay in sync with it.

All endpoints are versioned under `/v1`. List endpoints accept `limit`/`offset` pagination. Errors return a standard envelope: `{ "error": { "code": str, "message": str, "details": object|null } }`.

## Health

```
GET /v1/health

GET /v1/ready
```

---

## Papers

```
POST   /v1/papers/upload        -> 202 Accepted, returns job id

GET    /v1/papers?limit=&offset=

GET    /v1/papers/{id}

GET    /v1/papers/{id}/chunks?limit=&offset=

DELETE /v1/papers/{id}

POST   /v1/papers/{id}/reindex  -> 202 Accepted, returns job id
```

`reindex`'s body is `{"embedding_model": <name>}` or empty. A named model re-embeds the paper's existing chunks under that model/version, leaving its current collection untouched. An empty body instead re-parses the paper's stored PDF and rebuilds its metadata, chunks and vectors under the currently configured model — how a paper ingested before a parser fix gets corrected without a delete-and-re-upload. See `core/reindex.py` for why these are two functions behind one endpoint rather than one with a flag.

---

## Query

```
POST /v1/query              -> supports streaming (SSE) for the common case

POST /v1/compare            -> 202 Accepted, returns job id (long-running)

POST /v1/literature-review  -> 202 Accepted, returns job id (long-running)
```

---

## Experiments

An Experiment is a pipeline-configuration run. Evaluation is the set of metrics attached to that run (1:1) — there is no separate evaluation flow for normal use.

```
POST /v1/experiments/run             -> 202 Accepted, returns job id

GET  /v1/experiments?limit=&offset=

GET  /v1/experiments/{id}

GET  /v1/experiments/{id}/evaluation
```

## Ad-hoc Evaluation (debugging only)

```
POST /v1/evaluate   -- evaluates a single Q&A pair outside of an experiment; not part of the normal experiment flow
```

---

## Jobs

```
GET /v1/jobs/{id}   -> status: queued | running | succeeded | failed, plus result reference
```

---

## Config

```
GET /v1/config   -- introspect the currently active pipeline configuration
```

---

# 8. Database Design

Relational Database: PostgreSQL (required — see §12 Docker Deployment)

Tables

Paper

- id
- title
- authors
- abstract
- year
- doi
- checksum (for upload dedup)
- storage_path
- status (processing / ready / failed)

Chunk

- id
- paper_id
- text
- chunk_type
- page_number
- section (abstract / introduction / methodology / results / discussion / conclusion)

Citation

- id
- generation_id
- chunk_id
- claim_text
- faithfulness_score

IndexVersion (Collection)

- id
- embedding_model
- embedding_model_version
- vector_db_collection_name
- created_at

SearchLog (formerly "Query")

- id
- query_text
- created_at
- response_id
- pipeline_configuration_id (FK -> PipelineConfiguration)
- response_time_ms

PipelineConfiguration

- id
- embedding_model
- chunking_strategy
- retriever
- reranker
- llm
- created_at

Normalizes what was previously a free-form `Experiment.configuration` blob so pipeline configs are queryable/comparable across runs (e.g. "all experiments using bge-small + hybrid retriever").

Experiment

- id
- pipeline_configuration_id (FK -> PipelineConfiguration)
- dataset_id (FK -> Dataset)
- timestamp

Evaluation

- id
- experiment_id
- metrics

Dataset

- id
- name
- version
- description
- created_at

Stores evaluation dataset versions (see `PRD.md` §8 Benchmark Dataset) — keeps evaluation results comparable across dataset changes.

PromptTemplate

- id
- name
- version
- description
- system
- template

Mirrors the `prompts/*.yaml` schema that `core/generation/prompts.py` already validates, so a prompt can move from file to database without changing shape.

`system` and `template` are separate columns rather than one blob, and that split is a security control rather than formatting. Everything the model is instructed to *do* lives in `system`; retrieved chunk text is interpolated only into `template` and is delivered as a separate user message. That is the mechanism enforcing "retrieved chunk content is untrusted data, never instructions" (§14) — merging the two columns would put untrusted text in the instruction slot by default. `system` is therefore required, not nullable.

Every `Experiment` records which prompt id/version was used (once this table exists in Phase 4) — required for reproducibility, since prompt changes affect generated responses and evaluation metrics just as much as pipeline config does.

Job

- id
- type (ingest / reindex / experiment / literature_review / evaluate)
- status
- result_ref — pointer to an entity the job produced (a paper id, an experiment id)
- result (JSONB, nullable) — a *document* the job produced, for outputs with no entity of their own: literature reviews, comparisons, evaluation reports, benchmark summaries. A self-describing envelope: `schema_version`, `type`, `payload`, `metadata`, so a stored document is readable without the code that wrote it. A table per feature would be a migration per feature for rows only the producing job reads; promotable to its own table if reviews later become first-class entities with their own lifecycle (sharing, editing, history).
- error
- detail (JSONB) — what the job was asked to do
- created_at
- completed_at

---

# 9. Folder Structure

This structure matches `implementation_plan.md` exactly — the two documents previously diverged and have been unified.

```
research-rag/

core/
│
├── parser/
├── chunking/
├── embeddings/
├── retrieval/
├── reranking/
├── db/           (SQLAlchemy models, session, repositories, unit of work)
├── llm/          (LLMProvider ABC + ollama / openai_compatible)
├── agents/       (supervisor, orchestrator, specialists, tools)
├── generation/   (prompts, pipeline strategies, citations, Answer)
├── evaluation/
├── engine.py     (RAGEngine — the question-answering entry point)
├── services.py   (composition root: settings → wired services, shared by CLI + API)
└── ingestion.py  (parse → chunk → embed → Postgres + Chroma)

alembic/         (migrations; alembic.ini at the repository root)

api/

cli/              (the `rag` command; a thin shell over core/services.py)

frontend/

experiments/

configs/

prompts/         (versioned prompt YAML: id, version, description, system, template)

datasets/

benchmarks/

docker/

docs/

tests/

.github/workflows/   (CI pipeline)
```

Frontend

```
components/

pages/

hooks/

services/

types/

styles/
```

---

# 10. Configuration System

The platform should support YAML-based configuration.

Example

```yaml
embedding_model: bge-small

vector_database: chromadb

retriever: hybrid

reranker: bge-reranker-v2-m3

llm: llama3.2:3b

evaluation:
  ragas: true
```

The backend should dynamically construct the pipeline from the configuration.

---

# 11. Logging

Log

- User queries
- Retrieval latency
- Generation latency
- Errors
- Experiment execution
- Evaluation metrics

Future

- LangSmith
- OpenTelemetry

---

# 12. Docker Deployment

Containers

```
Frontend

↓

Backend

↓

Vector Database (ChromaDB)

↓

PostgreSQL (required — stores Paper/Chunk/Experiment/Evaluation/Job records)

↓

Redis (required — backs the RQ job queue)
```

Users should only need

```
git clone

docker compose up
```

to start the application. CI runs separately in GitHub Actions (see §15 CI/CD & Evaluation Gate) and is not part of local `docker compose up`.

---

# 13. Security

MVP (not deferred)

- API-key authentication middleware on all endpoints
- Upload validation: file size/type limits, filename sanitization, checksum-based dedup
- Rate limiting on LLM-calling endpoints
- Secrets via environment variables, never logged
- Prompt-injection awareness: retrieved chunk content is treated as untrusted data within prompts, never as instructions

Future

- Role-based access control
- Multi-user support

---

# 14. Scalability

Architecture should allow:

- Additional embedding models
- Additional vector databases
- Additional LLMs
- Additional retrieval algorithms
- Additional evaluation metrics

without major code changes.

Note: this describes component-swap scalability (interchangeable providers via stable interfaces), which is distinct from load-bearing scalability (concurrent users, corpus size under real load). The v1 MVP intentionally limits load-bearing scalability claims to the locked default stack (see `PRD.md` §5a MVP Scope Lock) and the benchmark corpus size; broader providers remain interface-compatible but untested at scale until post-MVP.

---

# 15. CI/CD & Evaluation Gate

## Continuous Integration

GitHub Actions runs on every pull request:

1. Lint (ruff)
2. Type-check (mypy)
3. Unit tests
4. Evaluation regression gate (see below)

Introduced from Phase 1 of `implementation_plan.md`, not deferred to a later hardening phase.

## Evaluation Regression Gate

A small "smoke" subset of the benchmark dataset (~10-15 queries, fast enough to run per-PR) is evaluated in CI. The PR fails if retrieval (nDCG@10) or generation (Faithfulness) metrics regress beyond a defined threshold (e.g. 5%) against a committed baseline stored at `benchmarks/baseline.json`. This depends on the benchmark dataset described in `PRD.md` §8 Benchmark Dataset existing before the gate can be enabled.

---

# 16. Design Principles

The system should follow:

- Modular Architecture
- Separation of Concerns
- Dependency Injection
- Configuration over Hardcoding
- Extensibility
- Reproducibility
- Experiment-driven Development

Every component should be independently replaceable.

---

# 17. Future Architecture

Potential future modules

- GraphRAG
- Knowledge Graph
- Citation Graph
- Paper Recommendation Engine
- Research Gap Detection
- Multimodal Retrieval
- Additional agent roles beyond the v1 set — e.g. a planning agent that proposes its own experiment configurations, or a methodology-extraction specialist
- Native-SDK LLM providers (Anthropic Claude, Google Gemini) — neither speaks the OpenAI Chat Completions protocol, so each needs its own `LLMProvider` implementation rather than a `base_url` change (ADR-0009)
- **Cloud Deployment** — frontend on Vercel, backend on a rented VPS/cloud VM, optional Docker Compose → Kubernetes migration. Note this now means *hosting the application*: cloud **inference** is already a v1 configuration option via `OpenAICompatibleProvider` (ADR-0009), and vLLM/TGI is reachable today through that same provider rather than being a future item.

Agentic RAG left this list in favor of v1 scope — see §5 Agent Layer and `docs/adr/0010-multi-agent-architecture.md`.
- Multi-user Collaboration

The architecture should be flexible enough to integrate these modules without requiring major redesign.
