# Implementation Plan

# Research Paper RAG Platform with Evaluation Harness

> **This file defines *what* each phase contains and in what dependency order. It
> is not a status record** — the current position lives in
> [`docs/build-plan.md`](docs/build-plan.md), which is updated as work lands.
> As of 2026-08-07: Phases 1-3 complete; Phase 4's REST API, async job queue and
> agentic layer complete; literature review shipped. Paper comparison, the
> benchmark corpus, the evaluation harness, experiment tracking and the frontend
> are not built.

**Version:** 0.2  
**Status:** Draft

---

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

.github/workflows/

# Overview

This document outlines the implementation roadmap for building the Research Paper RAG Platform.

Development follows a **core-first approach**, where the AI pipeline is built before APIs, frontend, and deployment. Each phase should produce a functional, testable system that can be validated independently.

---

# Development Principles

- Build the core engine before the application.
- Every phase must produce a working deliverable.
- Develop components as reusable modules.
- Write tests alongside implementation.
- Keep modules loosely coupled.
- Focus on extensibility rather than optimization.
- Continuously document design decisions.
- **Reduce implementation breadth, not product capabilities** (see `PRD.md` §5a): every feature below ships in v1; each swappable component ships with one or two concrete implementations rather than the full eventual breadth.

## Timeline note (30-day compressed build)

The phase descriptions below define *what* gets built and in what dependency order; they are not meant to be read as sequential multi-week phases end-to-end. For the initial build, Phases 1-4 (core engine, evaluation engine, experiment framework, backend API) and the first slice of Phase 5 (frontend) are interleaved into a single ~30-day schedule:

- Week 1: Phase 1 modules — ingestion through vector storage, plus standing up Postgres early rather than waiting for Phase 4.
- Week 2: Phase 1 modules — retrieval, reranking, QA generation, `RAGEngine` facade, plus a thin FastAPI wrapper (start of Phase 4).
- Week 3: Literature review + paper comparison generation (Phase 1 scope), Phase 2 (evaluation harness + benchmark dataset), Phase 3 (pipeline builder + experiment tracking).
- Week 4: Phase 5 frontend (core pages only), Phase 7 Docker Compose packaging pulled forward, Phase 6/8 items limited to what's needed for a stable, demoable release (structured request logging, README, ADRs).

Phases 6 (deeper production hardening) and 8 (full documentation/portfolio polish) continue past the initial 30-day build as fast-follow work, not blocking the first usable release.

---

# Phase 1 – Core RAG Engine

## Goal

Build a fully functional RAG engine as a standalone Python package.

No frontend.

No REST API.

No database other than the vector database.

The engine should be executable directly from Python.

---

## Modules

### Paper Ingestion

Implement:

- PDF loading
- File validation (max file size, max page count)
- Corrupted-PDF detection with a clear rejection error
- Scanned/image-only PDF detection (no extractable text layer) with a clear rejection error (OCR fallback tracked post-MVP, see Future Phases)
- Checksum-based upload deduplication
- Document storage

---

### Metadata Extraction

Extract:

- Title
- Authors
- Abstract
- Keywords
- Publication Year
- DOI

---

### Document Parsing

Parse papers into logical sections.

Examples:

- Abstract
- Introduction
- Methodology
- Results
- Discussion
- Conclusion

---

### Chunking

Implement Recursive Chunking as the sole v1 default (see `PRD.md` §5a). Fixed remains available as a trivial fallback. Semantic Chunking is the documented next implementation to add post-v1, behind the same `Chunker` interface.

Each concrete chunker self-registers under a string key via `core/registry.py` (`register("chunking", "recursive")(RecursiveChunker)`), so the future config-driven pipeline builder can resolve `chunker: recursive` without a central if/elif chain. The same registry pattern is used for embeddings, retrieval, reranking, and generation/llm.

---

### Embedding

Support multiple embedding models via one shared sentence-transformers-based embedder class, parametrized by model name and query/passage instruction-prefix template.

Initially:

- `BAAI/bge-small-en-v1.5` (default)
- `intfloat/e5-base-v2` (comparison)

---

### Vector Database

Integrate

- ChromaDB

Abstract the implementation so other vector databases can be added later.

---

### Retrieval

Implement:

- Dense Retrieval
- BM25 Retrieval
- Hybrid Retrieval

Retrieval-strategy comparison is the core thesis of this project (see `PRD.md` §5a MVP Scope Lock), so all three ship in MVP rather than being deferred to interfaces-only.

---

### Reranking

Create the reranker interface and integrate one real reranker model (`BAAI/bge-reranker-v2-m3`, Apache-2.0 — see `system_design_document.md` §5 Reranking Module) rather than a passthrough stub, since reranking directly feeds the retrieval-quality experiments this project is built around. Jina's reranker (CC-BY-NC-4.0, non-commercial-only) remains a valid future optional implementation.

---

### LLM Providers

Build `core/llm/` before generation — both the generation module and the agent layer depend on it. See `docs/adr/0009-provider-agnostic-inference.md`:

- `LLMProvider` ABC — completion, streaming, Pydantic-validated structured output, and a `supports_tools` capability flag
- `OllamaProvider` — the default. Local, no API key, zero metered cost. Startup validation: Ollama installed, running, model present, actionable error, never auto-download
- `OpenAICompatibleProvider` — written against the OpenAI Chat Completions wire protocol, so one class covers OpenAI, OpenRouter, vLLM, LM Studio, LocalAI, Together AI, Groq, Fireworks AI, DeepInfra, and any self-hosted OpenAI-compatible endpoint via `base_url` + `api_key` + `model`
- Both wrap LangChain chat models (`ChatOllama` / `ChatOpenAI`) per ADR-0008, yielding a `BaseChatModel` — the type LangGraph's agent constructors consume
- Registered via `core/registry.py` so `provider: ollama` / `provider: openai_compatible` resolve from YAML
- API keys from environment variables only, never committed config

---

### Generation

Implement:

- Question answering via the `linear` pipeline strategy (retrieve → rerank → generate → cite), as a LangGraph graph
- Citation generation
- Literature review generation (multi-paper synthesis: summaries, common findings, contradicting findings, methodology comparison, citations)
- Paper comparison (similarities, differences, methodology/results comparison, strengths/limitations, citation-backed)
- Versioned prompt templates (`prompts/*.yaml`, each with id/version/description/template) loaded by the generation module rather than hardcoded strings — required for the reproducibility guarantees in §8 Evaluation Reproducibility
- The `Answer` object returned by the engine carries `text`, `citations`, `retrieved_chunks`, `reranked_chunks`, and the exact `final_prompt` sent to the LLM — this is what makes the Phase 2 Faithfulness/Answer-Relevance metrics computable at all, not an optional extra

---

### Agent Layer

Implement the `agentic` pipeline strategy on LangGraph, in `core/agents/` — see `docs/adr/0010-multi-agent-architecture.md`. Build this *after* the linear pipeline works end to end, so there is a known-good baseline to compare against:

- **Supervisor** — intent routing to QA / literature review / comparison. Structured output over a fixed enum, no tools. Bypassed when the API route already declares intent
- **Research Orchestrator** — task decomposition, the shared `ResearchState`, parallel fan-out across papers/themes, per-run budget enforcement (max turns / tool calls / wall-clock), partial-failure handling, result aggregation, agent-trace emission
- **Specialist agents** — `RetrievalAgent` (retrieve → grade → rewrite loop), `SynthesisAgent` (chunks → cited prose), `CritiqueAgent` (claim ↔ chunk verification)
- **Tools** — deterministic, non-LLM wrappers over existing `core/` modules: `search_papers`, `retrieve_chunks`, `rerank`, `fetch_paper_metadata`
- Both `linear` and `agentic` registered as selectable pipeline strategies, so Phase 2/3 can measure them against each other
- Reproducibility: temperature 0 throughout, cache key extended with `(agent id, turn index)`, full agent trace persisted on the `Answer`/`Job` record, budget caps bounding cost and variance
- `supports_tools`-aware fallback: constrained structured-output routing when the configured backend doesn't do tool calling

---

### CI Pipeline

Introduce GitHub Actions as soon as the core engine has testable code (this phase), not deferred to Phase 6:

- Lint (ruff)
- Type-check (mypy)
- Unit tests

The evaluation regression gate is added once Phase 2's benchmark dataset exists.

---

## Testing

Test the engine entirely from Python.

Example

```python
engine.load_documents()

engine.index()

response = engine.ask(
    "Compare FlashAttention and PagedAttention."
)
```

---

## Deliverables

- Standalone RAG engine
- Configurable pipeline
- Basic citations
- Unit tests
- CI pipeline (lint, type-check, unit tests)

---

# Phase 2 – Evaluation Engine

## Goal

Build an independent evaluation framework.

The evaluation engine should operate separately from the RAG engine.

---

## Benchmark Dataset Construction

A prerequisite for trustworthy metrics — Recall@K/Precision@K/MRR/nDCG require labeled ground truth, which does not exist without this step:

- Curate a fixed, thematically-clustered corpus (~12-15 papers for v1, sized to fit the initial build timeline; expanding toward ~30-50 papers is a fast-follow)
- Generate candidate queries and relevance labels with LLM assistance
- Manually validate a sample (~20%) of labels before treating the set as ground truth
- Version the dataset under `benchmarks/`

---

## Retrieval Metrics

Implement

- Recall@K
- Precision@K
- MRR
- nDCG

---

## Generation Metrics

**v1:** Faithfulness, Answer Relevance.

**Fast-follow:** Context Precision, Context Recall, Citation Faithfulness/Precision. The citation-generation feature ships in full in v1 (Phase 1); only the automated LLM-judge scoring of citation faithfulness is deferred.

---

## Performance Metrics

Measure

- Retrieval latency
- Generation latency
- Token usage
- Overall response time

---

## Evaluation Reproducibility

- Pin LLM-judge calls to temperature 0
- Cache judge responses by (prompt hash, model id, config hash)
- Report mean ± std over ≥3 repeated runs for stochastic metrics

---

## Evaluation Reports

Generate

- JSON
- CSV

Store evaluation results.

---

## CI Regression Gate

Extend the Phase 1 CI pipeline: run a fast ~10-15 query subset of the benchmark dataset on every PR, failing the build if nDCG@10 or Faithfulness regress beyond a defined threshold (e.g. 5%) against `benchmarks/baseline.json`.

---

## Deliverables

- Evaluation engine
- Metric reports
- Automated evaluation pipeline
- Benchmark dataset with validated ground truth
- CI evaluation-regression gate

---

# Phase 3 – Experiment Framework

## Goal

Create a reproducible experimentation platform.

MVP configs default to the locked stack in `PRD.md` §5a (MVP Scope Lock) — bge-small/e5-base embeddings, ChromaDB, recursive chunking, Ollama as the sole LLM provider. Other providers/strategies stay swappable via the same config system but aren't the tuned default.

Each `Experiment` run records the `PipelineConfiguration` used (embedding model, chunking strategy, retriever, reranker, LLM) and, once Postgres exists (Phase 4), the `Dataset` version and `PromptTemplate` id/version — see `system_design_document.md` §8 for the schema. This is what makes repeated evaluation runs actually comparable.

---

## Configuration System

Support YAML configuration.

Example

```yaml
embedding_model: bge-small

chunking: recursive

retriever: dense

reranker: bge-reranker-v2-m3

llm: llama3.2:3b
```

---

## Pipeline Builder

Automatically construct the RAG pipeline from configuration.

---

## Experiment Runner

Execute experiments.

Store:

- Configuration
- Outputs
- Metrics
- Runtime

---

## Experiment Comparison

Compare multiple experiments.

Examples

- Different chunk sizes
- Different embedding models
- Different retrieval methods

---

## Deliverables

- Experiment runner
- Configuration system
- Experiment comparison framework

---

# Phase 4 – Backend API

## Goal

Expose the RAG platform through a REST API.

The backend should primarily orchestrate the already-built core modules.

---

## API Endpoints

The full, canonical endpoint contract lives in `system_design_document.md` §7 API Design — this phase implements that contract rather than re-specifying it here, to avoid the two documents drifting out of sync.

Highlights implemented in this phase:

- Versioned routes (`/v1`), pagination on list endpoints, standard error envelope
- Async job endpoints (`GET /v1/jobs/{id}`) backing long-running operations (ingestion, reindexing, experiment runs, literature review)
- Health/readiness endpoints
- Security middleware: API-key authentication on all endpoints, rate limiting on LLM-calling endpoints, upload validation
- Database migrations via Alembic for the expanded schema (`system_design_document.md` §8)

---

## Deliverables

- FastAPI backend
- Swagger/OpenAPI documentation (the canonical API contract once implemented)
- API tests
- Alembic migrations
- Security middleware (auth, rate limiting, upload validation)

---

# Phase 5 – Frontend

## Goal

Build a modern web interface.

The frontend should consume the REST API without containing business logic.

---

## Pages

### Dashboard

Overview of the platform.

---

### Paper Management

- Upload
- Browse
- Delete

---

### Search

- Ask questions
- Display citations
- View retrieved chunks

---

### Literature Review

Generate structured literature reviews.

---

### Paper Comparison

Compare two or more papers.

---

### Experiments

- Run experiments
- Compare experiments
- View history

---

### Metrics Dashboard

Visualize

- Retrieval metrics
- Generation metrics
- Latency
- Performance
- Cost

---

## Deliverables

Fully functional frontend connected to the backend.

---

# Phase 6 – Production Engineering

## Goal

Harden further. CI (Phase 1), the evaluation-regression gate (Phase 2), and security middleware (Phase 4) are already in place by this point — this phase deepens reliability, maintainability, and software quality rather than introducing them for the first time.

---

## Logging

Implement

- Request logs
- Retrieval logs
- Errors
- Experiment logs

---

## Error Handling

Implement

- Input validation
- Exception handling
- Retry mechanisms

---

## Configuration

Improve

- Environment variables
- YAML configuration
- Settings management

---

## Testing

Implement

- Unit tests
- Integration tests
- API tests
- End-to-end tests

---

## Performance

Optimize

- Retrieval
- Embedding generation
- Index creation

---

## Deliverables

Production-quality backend and core engine.

---

# Phase 7 – Docker & Deployment

## Goal

Package the application for simple deployment.

---

## Dockerize

Create containers for

- Frontend
- Backend
- ChromaDB
- PostgreSQL (required — see `system_design_document.md` §12)
- Redis (required — backs the Phase 1 job queue)

---

## Docker Compose

Users should be able to run

```bash
docker compose up
```

and immediately start using the application.

---

## Documentation

Provide

- Installation Guide
- Docker Guide
- Environment Setup

---

## Deliverables

Dockerized application with one-command startup.

---

# Phase 8 – Documentation & Project Polish

## Goal

Prepare the project for open-source release and portfolio presentation.

---

## Documentation

Complete

- README
- Architecture Guide
- API Documentation
- Developer Guide
- Contribution Guide

---

## Benchmarks

Publish

- Retrieval benchmarks
- Evaluation results
- Experiment comparisons

---

## Demo

Create

- Sample datasets
- Screenshots
- Demo video

---

## Repository Cleanup

Organize

- Folder structure
- Code comments
- Naming consistency
- Example configurations

---

## Deliverables

A polished, well-documented repository suitable for recruiters and open-source contributors.

---

# Future Phases

These features will only be implemented after the MVP is complete.

---

## Advanced Retrieval

Dense, BM25, and Hybrid retrieval are MVP (see Phase 1) — the items below are genuinely post-MVP:

- Parent-Child Retrieval
- Multi-query Retrieval
- Query Expansion
- Adaptive Retrieval

---

## Advanced AI Features

- GraphRAG
- Context Compression
- Additional agent roles beyond the v1 set (planning agent that proposes its own experiment configs, methodology-extraction specialist)

Agentic RAG and Reflection both moved into v1 — the multi-agent architecture (Phase 1) ships the supervisor/orchestrator/specialist topology, and the `CritiqueAgent` is the reflection step. See `docs/adr/0010-multi-agent-architecture.md`.

---

## Research Intelligence

- Citation Graph
- Research Gap Detection
- Related Paper Recommendation
- Timeline Visualization
- Contradiction Detection

---

## Multimodal Support

Support retrieval from

- Figures
- Tables
- Charts
- Equations

---

## Cloud Deployment

MVP hosting is local-only (Docker Compose on the developer's own machine — no metered cost, see `PRD.md` §5a). Once a hosted deployment is actually wanted:

- Frontend on Vercel (or Netlify) — static/serverless hosting is a fit for the Next.js frontend only
- Backend on a rented VPS or cloud VM (Railway, Render, Fly.io, DigitalOcean, ...) — **not** Vercel/Netlify serverless functions, which can't host the long-running FastAPI process, the RQ worker (a persistent background process, not a request/response function), Postgres, Redis, or Chroma
- Optional vLLM/TGI serving backend as a production-throughput upgrade over Ollama for real concurrent traffic
- Optional Docker Compose → Kubernetes migration
- Reintroduce cloud LLM providers as *opt-in* `LLMProvider` config — no code change needed, since Groq (among others) is already a registered provider (`core/llm/`, ADR-0009); this is the point where metered API cost is deliberately accepted, paired with the rate-limiting middleware already built in v1 (`system_design_document.md` §13)

This phase alone (single-tenant: one deployment, one shared `API_KEY`, no per-user accounts) needs no core application changes — see the next section for what actually does.

---

## Enterprise Features

- **Multi-user support** — the genuinely large item, not yet designed. Distinct from Cloud Deployment above: a hosted-but-single-tenant instance (just the owner, reachable over the internet) needs none of this. Letting other people sign up and bring their own papers does. Concretely:
  - Real accounts (login/OAuth) replacing today's single shared `X-API-Key` (`api/middleware/auth.py`) — that middleware is deliberately the smallest thing that's *actually secure* for one tenant, not a foundation to extend into per-user identity
  - A `User` table, and `user_id` scoping on `Paper`/`Chunk`/`Job`/`Experiment`/`Evaluation` — today every row is global, visible to whoever holds the one API key
  - A persisted `Conversation`/`Message` entity — chat currently has no server-side history at all; `hooks/use-chat.ts` keeps the thread in React state only, lost on refresh, by design for a single local user
  - Per-user quota on the rate limiter (`api/middleware/rate_limit.py`) — it already keys by caller identity (API key or IP) and calls out its own fixed-window/in-process limits as things to fix "when there is more than one process to coordinate," which is exactly the regime multi-user hosting introduces
  - Per-user isolation in the vector store — Chroma collections are namespaced `{embedding_model}::{version}` today (`core/retrieval/vector_store/`), with no per-user dimension
  - User profiles, billing/usage visibility if LLM cost is passed through
- Kubernetes (see Cloud Deployment above)
- Monitoring
- Role-based access

Note: authentication, rate limiting, and CI/CD are no longer "future" — they are MVP requirements delivered in Phases 1, 2, and 4 (see `PRD.md` §9 Security/Maintainability and `system_design_document.md` §13/§15). What they deliver is single-tenant, though; multi-user RBAC and the Cloud Deployment phase above remain genuinely deferred, and deliberately so — see `docs/adr/0005-local-first-hosting.md`.

---

## Deferred Engineering Polish

Lower priority, tracked but not blocking MVP:

- Cost-per-query ($) dashboard metric — zero on the default local provider, so not blocking; genuinely useful once a metered OpenAI-compatible endpoint is configured (ADR-0009), particularly for multi-call agentic runs
- Structured request-level logging with correlation/request IDs across API log lines
- Pre-commit hooks, dependency lockfile *governance process* (the lockfile itself, `uv.lock`, is already committed from day one), CHANGELOG
- Load testing (k6/locust)
- OCR fallback for scanned/image-only PDFs

Architecture Decision Records are **not** deferred — `docs/adr/` is populated starting Phase 1 Day 1, capturing the non-obvious calls made during planning (dependency manager, LLM provider, reranker license swap, LangChain scope, hosting model, reduced implementation breadth).

---

# Milestone Summary

| Phase  | Milestone                | Outcome                                                                    |
| ------ | ------------------------- | --------------------------------------------------------------------------- |
| 1      | Core RAG Engine + CI      | Standalone modular RAG library, CI pipeline live                          |
| 2      | Evaluation Engine + Gate  | Automated evaluation framework, benchmark dataset, CI regression gate live |
| 3      | Experiment Framework      | Configurable experiment platform                                          |
| 4      | Backend API               | REST API (canonical contract), async jobs, security middleware           |
| 5      | Frontend                  | Complete web application                                                  |
| 6      | Production Engineering    | Further hardening of reliability, maintainability                         |
| 7      | Docker & Deployment       | One-command local deployment                                              |
| 8      | Documentation & Polish    | Recruiter-ready open-source project                                       |
| Future | Advanced Features         | Research-oriented extensions                                              |

---

# MVP Completion Criteria

The MVP is complete when the platform can:

- Upload and index research papers, rejecting corrupted or scanned/image-only PDFs with a clear error
- Retrieve relevant context (dense, BM25, and hybrid)
- Answer research questions with citations pointing at real chunks/pages (automated citation-faithfulness *scoring* is fast-follow, see `PRD.md` §16 — the citation feature itself is v1)
- Generate literature reviews
- Compare research papers
- Evaluate retrieval and generation quality against the versioned benchmark dataset
- Run reproducible experiments with judge-determinism controls (temperature 0, caching, repeated-run variance reporting)
- Enforce API-key authentication and rate limiting on all endpoints
- Pass the CI pipeline (lint, type-check, unit tests) and the evaluation-regression gate on every merged PR
- Expose functionality through a versioned REST API
- Provide a web interface
- Be deployed using Docker Compose
- Include comprehensive documentation

At this stage, the project will serve as both a production-ready Research Paper RAG application and a modular experimentation platform for evaluating and improving Retrieval-Augmented Generation systems.
