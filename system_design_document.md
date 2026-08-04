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
      └───────────┼────────────┘
                  ▼
          Vector Database
                  │
                  ▼
           Embedding Models
                  │
                  ▼
            Large Language Model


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
- LangGraph — orchestrates the query/generation pipeline as an explicit graph (retrieve → rerank → generate → cite), keeping pipeline steps swappable and inspectable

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

MVP (see `PRD.md` §5a) — **Ollama only**, to guarantee zero metered inference cost in v1

- Ollama — local, models `llama3.2:3b` (default) and `qwen3:1.7b` (comparison)

Future (post-MVP, interface-compatible; reintroduced as opt-in in the Cloud Deployment phase — see `implementation_plan.md` Future Phases)

- Anthropic (Claude)
- OpenAI
- Google Gemini
- vLLM / TGI (self-hosted, higher-throughput alternative to Ollama for concurrent production traffic)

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

POST   /v1/papers/{id}/reindex  -> 202 Accepted, returns job id (re-embeds under a new embedding-model/version)
```

---

## Query

```
POST /v1/query              -> supports streaming (SSE) for the common case

POST /v1/compare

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
- template

Every `Experiment` records which prompt id/version was used (once this table exists in Phase 4) — required for reproducibility, since prompt changes affect generated responses and evaluation metrics just as much as pipeline config does.

Job

- id
- type (ingest / reindex / experiment / literature_review / evaluate)
- status
- result_ref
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
├── generation/
└── evaluation/

api/

frontend/

experiments/

configs/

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
- Agentic RAG
- Knowledge Graph
- Citation Graph
- Paper Recommendation Engine
- Research Gap Detection
- Multimodal Retrieval
- **Cloud Deployment** — frontend on Vercel, backend on a rented VPS/cloud VM, optional vLLM/TGI serving backend as a production-throughput upgrade over Ollama, optional Docker Compose → Kubernetes migration. This is also the natural point to reintroduce cloud LLM providers (Claude/OpenAI/Gemini) as opt-in `LLMProvider` implementations, since it's when the project would deliberately accept metered API cost — paired with the rate-limiting middleware already required in v1 (§13 Security).
- Multi-user Collaboration

The architecture should be flexible enough to integrate these modules without requiring major redesign.
