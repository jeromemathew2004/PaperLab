# ADR 0006: Reduce implementation breadth per component, not product capabilities

**Status:** Accepted
**Date:** 2026-08-05

## Decision

Every major feature in `PRD.md` ships in the MVP (question answering with citations, evaluation harness, literature review generation, paper comparison, advanced retrieval, experiment/pipeline infrastructure). What's minimized instead is the number of interchangeable implementations behind each swappable interface: one high-quality implementation per component category for v1 (two where a direct comparison is itself the point — embeddings, local LLM models), rather than the full breadth the PRD eventually wants. Concretely for v1: Recursive chunking only; `bge-small-en-v1.5` + `e5-base-v2` embeddings; ChromaDB only; Dense/BM25/Hybrid retrieval (full breadth — this is the project's actual thesis, not reduced); one reranker (`bge-reranker-v2-m3`); two LLM providers — Ollama (default, local) plus one OpenAI-compatible provider covering every endpoint on that wire protocol, which is breadth bought for the price of a single implementation rather than an exception to this ADR (see ADR-0009, which superseded the original "Ollama only with two local models" line here); one curated evaluation dataset (~12-15 papers) with a reduced v1 metric set (Recall@K/Precision@K/MRR/nDCG, Faithfulness, Answer Relevance — Context Precision/Recall and Citation Faithfulness scoring are fast-follow).

## Alternatives Considered

- **Trim product-facing features to hit the deadline** (drop literature review generation, paper comparison, or the evaluation harness from v1) — considered and explicitly rejected by the project owner, since a resume/portfolio-quality demonstration of the full platform vision was the stated priority over hitting the deadline with a narrower feature set.
- **Keep full implementation breadth as originally planned** (Claude+Ollama pair, Jina reranker, 30-50 paper benchmark, full 5-metric generation scoring, Sentence-Transformers as a second generic embedding option) and accept a multi-month timeline.

## Rationale

The size driver for this project is the number of distinct feature areas (QA, literature review, paper comparison, evaluation harness, experiment tracking) each requiring their own generation pipeline, prompts, and — for the harness — real metric-computation code, plus the full FastAPI+Postgres+Redis backend and Next.js frontend surrounding all of them. The number of embedding models or LLM providers behind any single interface is a much smaller cost driver by comparison. Reducing breadth therefore trims real (if modest) engineering time without cutting anything a user or reviewer would actually see as a missing capability.

## Trade-offs

This does not, by itself, make a 30-day timeline comfortable — the estimated effort for full feature scope at reduced breadth is still roughly 300-400 focused solo-engineering hours, which only fits a 30-calendar-day window at a very aggressive, low-slack pace. See `implementation_plan.md`'s timeline note and the agreed triage order (in project memory / conversation record) for what gets simplified first if the schedule slips: smaller benchmark dataset or fewer repeated evaluation runs, simpler literature-review/comparison prompt depth, plainer (not un-styled) frontend, and a minimal fixed-window rate limiter — all before touching the core QA + retrieval + citation path, which is never cut.
