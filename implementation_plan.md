# Implementation Plan

# Research Paper RAG Platform with Evaluation Harness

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

Implement:

- Fixed Chunking
- Recursive Chunking
- Semantic Chunking

---

### Embedding

Support multiple embedding models.

Initially:

- BGE
- Sentence Transformers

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

Create the reranker interface and integrate one real reranker model (Jina Reranker — see `system_design_document.md` §5 Reranking Module) rather than a passthrough stub, since reranking directly feeds the retrieval-quality experiments this project is built around.

---

### Generation

Implement:

- Question answering
- Citation generation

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

- Curate a fixed, thematically-clustered corpus (~30-50 papers)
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

Implement

- Faithfulness
- Context Precision
- Context Recall
- Answer Relevance
- Citation Faithfulness/Precision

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

MVP configs default to the locked stack in `PRD.md` §5a (MVP Scope Lock) — e.g. BGE embeddings, ChromaDB, recursive/semantic chunking, Claude/Ollama as the LLM pair. Other providers stay swappable via the same config system but aren't the tuned default.

---

## Configuration System

Support YAML configuration.

Example

```yaml
embedding_model: bge-large

chunking: semantic

retriever: dense

reranker: jina

llm: claude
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

- Agentic RAG
- GraphRAG
- Context Compression
- Reflection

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

## Enterprise Features

- Multi-user support
- Cloud deployment
- Kubernetes
- Monitoring
- Role-based access

Note: authentication, rate limiting, and CI/CD are no longer "future" — they are MVP requirements delivered in Phases 1, 2, and 4 (see `PRD.md` §9 Security/Maintainability and `system_design_document.md` §13/§15). Only multi-user RBAC and cloud/Kubernetes deployment remain genuinely deferred.

---

## Deferred Engineering Polish

Lower priority, tracked but not blocking MVP:

- Cost-per-query ($) dashboard metric
- Structured logging with correlation/request IDs
- Pre-commit hooks, dependency lockfile, CHANGELOG
- Architecture Decision Records (ADR) folder
- Load testing (k6/locust)
- OCR fallback for scanned/image-only PDFs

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
- Answer research questions with citations, including citation faithfulness scoring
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
