# Product Requirements Document (PRD)

# Research Paper RAG Platform with Evaluation Harness

**Version:** 0.1  
**Status:** Draft  
**Author:** Jerome Mathew  
**Last Updated:** TBD

---

# 1. Executive Summary

The Research Paper RAG Platform is a modular AI-powered application designed to help researchers, students, and engineers efficiently search, analyze, compare, and synthesize information from large collections of research papers.

Unlike traditional RAG applications that simply answer questions over uploaded PDFs, this platform emphasizes **retrieval quality, evaluation, experimentation, and reproducibility**. Users should be able to compare different RAG configurations, evaluate retrieval and generation quality, and conduct research with transparent citations.

The platform should be modular so that individual components (chunkers, embedding models, retrievers, rerankers, vector databases, and LLMs) can be swapped without modifying the rest of the system.

---

# 2. Problem Statement

Researchers often work with hundreds or thousands of research papers.

Current problems include:

- Reading large numbers of papers is time consuming.
- Finding relevant information across multiple papers is difficult.
- Existing PDF chatbots are limited to individual documents.
- Most RAG systems provide no way to evaluate retrieval quality.
- Developers cannot easily compare different RAG pipelines.
- Generated answers may contain hallucinations or unsupported claims.

The platform aims to solve these problems through an extensible research assistant combined with an evaluation framework.

---

# 3. Vision

Build a production-quality Research Paper Assistant capable of:

- Searching thousands of research papers
- Answering research questions
- Comparing scientific papers
- Generating literature reviews
- Evaluating RAG pipelines
- Benchmarking different retrieval strategies
- Providing transparent citations
- Supporting experimentation and future research

---

# 4. Goals

## Primary Goals

- Build a modular Research Paper RAG platform.
- Build a configurable retrieval pipeline.
- Build an automated evaluation harness.
- Allow experimentation with different RAG configurations.
- Produce reproducible evaluation results.
- Make the platform easy to extend.

---

## Secondary Goals

- Modern web interface
- Docker deployment
- REST API
- Dashboard for experiments
- Support multiple LLM providers

---

# 5. Non-Goals

The first version will NOT include:

- Fine-tuning language models
- Training embedding models
- Multi-user collaboration
- Cloud deployment
- Real-time collaboration
- Mobile application
- Knowledge graph generation
- GraphRAG
- Agentic RAG

These may be implemented in future versions.

---

# 5a. MVP Scope Lock

**Governing principle: reduce implementation breadth, not product capabilities.** Every major feature in this document ships in v1. What's minimized instead is the number of interchangeable implementations behind each swappable component — one (or two, where a comparison is the point) high-quality implementation per interface, not the full eventual breadth. Future work is primarily *adding new implementations* behind existing interfaces, not architectural rework.

- **Chunking:** Recursive only for v1 (single tuned default). Semantic chunking is the documented next implementation to add; Fixed chunking remains a trivial fallback.
- **Embedding model:** `BAAI/bge-small-en-v1.5` (tuned default) and `intfloat/e5-base-v2` (comparison option, proves the interface is swappable), both loaded via a shared sentence-transformers-based embedder.
- **Vector database:** ChromaDB only. FAISS/Qdrant/Milvus/Pinecone remain interface-compatible but out of scope for v1.
- **LLM providers:** Ollama only — no cloud LLM in the MVP, to guarantee zero metered inference cost. Local models: `llama3.2:3b` (default), `qwen3:1.7b` (comparison). Cloud providers (Claude, OpenAI, Gemini) remain interface-compatible via the same `LLMProvider` abstraction and are reintroduced as opt-in once a Cloud Deployment phase (see `implementation_plan.md` Future Phases) deliberately accepts metered cost.
- **Retrieval:** Dense, BM25, and Hybrid all stay in MVP — retrieval-strategy comparison is the actual thesis of this project, unlike embedding/vector-DB breadth.
- **Reranking:** One real reranker model (not a passthrough stub) — `BAAI/bge-reranker-v2-m3` (Apache-2.0). Jina's reranker was evaluated but is CC-BY-NC-4.0 (non-commercial-only) and was dropped in favor of a permissively-licensed default; it remains a valid future optional implementation.

Full cross-product support across every embedding model / vector DB / LLM provider is explicitly a post-MVP stretch goal, not a v1 requirement. Hosting for v1 is local-only (Docker Compose on the developer's own machine) — see `implementation_plan.md` Future Phases for the deferred Cloud Deployment phase.

---

# 6. Target Users

## Primary Users

- Students
- Researchers
- AI Engineers
- Software Engineers
- Data Scientists

## Secondary Users

- Professors
- Research Labs
- Organizations
- Technical Writers

---

# 7. User Stories

### Researcher

> I want to ask questions across hundreds of papers so that I can quickly understand a topic.

---

### Student

> I want the system to generate literature reviews with proper citations.

---

### AI Engineer

> I want to compare multiple embedding models and retrieval strategies.

---

### Researcher

> I want to compare two research papers side by side.

---

### Developer

> I want to evaluate multiple RAG pipelines using the same benchmark.

---

# 8. Functional Requirements

## Paper Management

The system shall:

- Upload research papers
- Delete papers
- View uploaded papers
- Store extracted metadata
- Organize papers

---

## Paper Processing

The system shall:

- Extract text
- Parse paper sections
- Chunk documents
- Generate embeddings
- Store vectors
- Validate uploads (max file size, max page count)
- Reject corrupted PDFs with a clear error
- Detect scanned/image-only PDFs (no extractable text layer) and reject with a clear error in v1 (OCR fallback is tracked post-MVP, not blocking)
- Deduplicate uploads via file checksum

---

## Retrieval

The system shall support:

- Dense Retrieval
- Sparse Retrieval (BM25)
- Hybrid Retrieval
- Metadata filtering

---

## Generation

The system shall:

- Answer research questions
- Generate citations
- Compare papers
- Generate literature reviews
- Summarize multiple papers

---

## Evaluation

The system shall calculate:

### Retrieval

- Recall@K
- Precision@K
- MRR
- nDCG

### Generation

**v1:** Faithfulness, Answer Relevance.

**Fast-follow (post-v1, not blocking):** Context Precision, Context Recall, Citation Faithfulness/Precision (does the cited chunk actually support the attached claim). Note this is a *metrics* scope trim only — citation generation itself (the feature: every answer carries citations pointing at real chunks/pages) ships in full in v1; only the automated LLM-judge score of citation faithfulness is deferred.

### Performance

- Latency
- Token Usage
- Retrieval Time
- Generation Time

### Benchmark Dataset (Ground Truth)

Retrieval metrics (Recall@K, Precision@K, MRR, nDCG) require labeled query→relevant-chunk judgments. The system shall:

- Maintain a fixed, thematically-clustered benchmark corpus (~12-15 papers for v1, sized to fit the initial build timeline; expanding toward the original ~30-50 paper target is a fast-follow) so cross-paper comparison/synthesis features are also exercisable
- Generate candidate queries and relevance labels with LLM assistance
- Manually validate a sample (~20%) of generated labels for quality before treating the set as ground truth
- Version the benchmark dataset so evaluation results remain comparable across changes

### Evaluation Reproducibility

LLM-judge-based metrics (Faithfulness, Context Precision/Recall, Answer Relevance, Citation Faithfulness) are inherently stochastic. The system shall:

- Pin judge LLM calls to temperature 0
- Cache judge responses by (prompt hash, model id, config hash)
- Report mean and standard deviation over at least 3 repeated runs for any stochastic metric

---

## Experimentation

The system shall:

- Save experiment configurations
- Compare experiments
- Store evaluation metrics
- Display experiment history

---

# 9. Non-Functional Requirements

## Performance

- Support thousands of papers
- Fast retrieval
- Low latency
- Efficient indexing

---

## Scalability

Architecture should support:

- Additional vector databases
- Additional embedding models
- Additional LLM providers
- Additional retrieval strategies

Note: this covers component-swap scalability (interchangeable providers), which is distinct from load-bearing scalability (concurrent users, corpus size at production scale). The v1 MVP scope (see §5a) intentionally limits load-bearing scalability claims to what is actually tested against the benchmark corpus.

---

## Reliability

- Graceful error handling
- Logging
- Recoverable failures

---

## Security

Security is an MVP requirement, not a future enhancement:

- Upload validation (file size/type limits, filename sanitization)
- Checksum-based upload deduplication
- Secrets managed via environment variables, never logged
- API-key authentication middleware guarding all endpoints
- Rate limiting on LLM-calling endpoints
- Retrieved content is treated as untrusted data within prompts, never as instructions (prompt-injection awareness)

---

## Maintainability

- Modular architecture
- Well documented
- Easily extensible
- Continuous Integration (lint, type-check, unit tests) required from early development, not deferred to a later phase
- Evaluation-as-regression-gate: CI fails a PR if retrieval or faithfulness metrics regress beyond a defined threshold against a committed baseline

---

## Usability

- Modern UI
- Minimal setup
- Docker deployment
- Simple configuration

---

# 10. Core Features

## Document Ingestion

- Upload PDFs
- Parse content
- Extract metadata

---

## Metadata Extraction

Extract:

- Title
- Authors
- Abstract
- Keywords
- Publication Year
- DOI

---

## Chunking

Support multiple strategies:

- Fixed
- Recursive
- Semantic

Recursive and Semantic are the MVP-tuned defaults; Fixed is a trivial fallback (see §5a).

---

## Embeddings

Support multiple embedding models. BGE is the MVP-tuned default; Sentence-Transformers is implemented to prove the interface is swappable (see §5a).

---

## Vector Database

MVP support:

- ChromaDB

FAISS and other vector databases remain interface-compatible but are post-MVP (see §5a).

---

## Retrieval

Support:

- Dense
- BM25
- Hybrid

---

## Reranking

One real reranker model ships in MVP (not a passthrough stub) — see §5a.

---

## Question Answering

Answer questions with citations.

---

## Literature Review Generation

Generate structured literature reviews.

---

## Paper Comparison

Compare methods, results, and conclusions across papers.

---

## Multi-document Synthesis

Generate answers using multiple research papers simultaneously.

---

## Evaluation Harness

Automatically evaluate retrieval and generation quality.

---

## Experiment Runner

Allow configurable experiments.

---

## Dashboard

Display:

- Uploaded papers
- Metrics
- Experiments
- Evaluation results

---

# 11. Future Features

Future versions may include:

- GraphRAG
- Agentic RAG
- Multimodal RAG
- Citation graphs
- Timeline visualization
- Knowledge graphs
- Research gap identification
- Contradiction detection
- Paper recommendation system
- Adaptive retrieval
- Context compression

---

# 12. Success Metrics

The project will be considered successful if it can meet the following measurable targets on the benchmark dataset (§8 Benchmark Dataset):

- Retrieval: nDCG@10 ≥ 0.7 and Recall@10 ≥ 0.8
- Generation: Faithfulness ≥ 0.85
- Performance: p95 end-to-end query latency < 8s (local Ollama LLM — the only provider in v1; a cloud-LLM latency target returns if/when the Future Cloud Deployment phase reintroduces one)
- Cost: no metered inference cost in v1 (Ollama-only, self-hosted). A per-query cost target only becomes meaningful again if a paid provider is reintroduced post-MVP.
- CI: the evaluation-regression gate (§9 Maintainability) passes on every merged PR
- Reproducibility: repeated evaluation runs report mean ± std within an agreed tolerance (see §9 Evaluation Reproducibility)

The project will also be considered successful if it can:

- Successfully index research papers
- Generate cited literature reviews with citation faithfulness above the target above
- Compare different RAG pipelines with statistically meaningful metric deltas
- Support the MVP-locked set of embedding models, retrieval methods, and LLM providers (§5a)
- Provide a useful experiment dashboard

---

# 13. Constraints

## Technical

- Python backend
- Local deployment for MVP
- Open-source technologies where possible
- Modular architecture

---

## Time

Development should be divided into incremental milestones.

Every milestone should result in a working application.

---

# 14. Risks

Potential risks include:

- Poor retrieval quality
- Hallucinations
- Large document processing times
- High inference costs
- Embedding incompatibilities
- Evaluation metric limitations
- Scalability challenges

Mitigation strategies should be documented throughout development.

---

# 15. Assumptions

- Users have access to research papers in PDF format.
- Users may use either local or hosted LLMs.
- Internet access may be required for cloud-hosted models.
- Local deployment is sufficient for the initial release.

---

# 16. Deliverables

The completed MVP should include:

- Research Paper RAG Platform
- Modular Retrieval Pipeline
- Evaluation Harness
- Experiment Runner
- Web Dashboard
- REST API (versioned, OpenAPI contract auto-generated from the FastAPI implementation)
- Docker Support
- Documentation
- Benchmark Results
- Benchmark corpus and ground truth dataset (§8 Benchmark Dataset)
- CI pipeline with lint/type-check/unit tests and an evaluation-regression gate

## Deferred / Tracked (Post-MVP)

Lower priority, explicitly not blocking MVP delivery:

- Cost-per-query ($) dashboard metric — moot while v1 is Ollama-only with no metered inference cost; becomes relevant again if a paid provider is reintroduced (see Future Phase: Cloud Deployment, `implementation_plan.md`)
- Structured request-level logging with correlation/request IDs across API log lines (distinct from the engine returning full intermediate state — retrieved/reranked chunks, final prompt, citations — which is in scope for v1 since the evaluation harness depends on it)
- Pre-commit hooks, dependency lockfile governance process (note: `uv.lock` is still committed from day one as a free byproduct of using `uv`, this only defers building process/enforcement around it), CHANGELOG
- Load testing (k6/locust) to substantiate latency NFRs with real numbers
- OCR fallback for scanned/image-only PDFs (rejected with a clear error in MVP, see §8 Paper Processing)
- Expanding the benchmark corpus from ~12-15 papers (v1) toward the original ~30-50 paper target
- Context Precision, Context Recall, and Citation Faithfulness/Precision *metrics* (§8 Evaluation Generation) — the citation-generation feature itself ships in v1

Note: Architecture Decision Records are **not** deferred — `docs/adr/` is populated from day one (see `implementation_plan.md` Phase 1) to capture the non-obvious calls made during planning before that reasoning is lost.

---

# 17. Long-Term Vision

The long-term objective is to evolve this project into a comprehensive AI-powered Research Assistant platform capable of assisting researchers throughout the research lifecycle.

Future capabilities include:

- Research discovery
- Literature review automation
- Scientific paper comparison
- Research trend visualization
- Research gap discovery
- Advanced RAG benchmarking
- AI-assisted scientific exploration

The platform should ultimately serve as both a research productivity tool and a modular experimentation platform for Retrieval-Augmented Generation research.
