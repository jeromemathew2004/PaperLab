# Progress Log

Running log of what's been built, kept in resume-friendly language. Updated as milestones land.

## 2026-08-05 — Day 1: Planning reconciliation + repo scaffold

- Audited and rewrote three architecture/product-requirements documents (PRD, system design, implementation plan) to close a gap where the docs excluded themselves from version control, and to reconcile ~10 scope decisions (LLM provider, reranker model/license, embedding models, chunking strategy, evaluation dataset size/metrics, database schema) made during planning.
- Authored 6 Architecture Decision Records capturing the reasoning behind key engineering trade-offs (dependency tooling, LLM provider selection under a zero-cost constraint, third-party framework scope, open-source license compliance for ML model selection, deployment model).
- Set up Python tooling from scratch: `uv` for dependency management, `ruff` for linting, `mypy` for type checking, `pytest` for testing, all wired into a GitHub Actions CI pipeline.
- Scaffolded a modular package structure (8 independently-swappable subsystems: document parsing, chunking, embeddings, retrieval, reranking, generation, evaluation, plus API/frontend/Docker layers) designed around clean interface boundaries so new model/provider implementations can be added without touching existing code.
