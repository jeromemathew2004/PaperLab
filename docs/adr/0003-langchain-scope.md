# ADR 0003: LangChain scope — selective use behind project-owned interfaces

**Status:** Accepted
**Date:** 2026-08-05

## Decision

LangChain is used only for two things: `PyPDFLoader` (PDF loading, backed by `pypdf`) and the LangChain Chroma vector-store integration. Both are wrapped behind this project's own interfaces (`DocumentLoader`-style loading in `core/parser/`, the `VectorStore` ABC in `core/retrieval/vector_store/`). LangChain types never leak outside the infrastructure layer. Chunking, embeddings, retrieval logic, reranking, generation, pipeline orchestration, and evaluation are all independent of LangChain.

## Alternatives Considered

- **Skip LangChain entirely** — write a bespoke PDF loader and call `chromadb` directly. Considered since Phase 1 only ever has one loader and one vector DB behind our own ABCs, so LangChain's abstraction wasn't strictly necessary to get the same result.
- **Adopt LangChain broadly** across chunking/retrieval/generation as many RAG tutorials do.

## Rationale

`system_design_document.md` §4 already scopes LangChain narrowly ("document loaders and vector-store adapters"); this ADR confirms that scope after directly weighing "skip it" against it. Using `PyPDFLoader` and the Chroma integration avoids reimplementing well-tested, already-correct code for two specific, narrow jobs, while keeping LangChain a swappable implementation detail — not a load-bearing architectural dependency — for everything that constitutes this project's actual value (chunking strategy, retrieval/reranking logic, evaluation).

## Trade-offs

Slightly more integration code up front (wrapping LangChain's loader/vector-store objects behind our own types) than calling LangChain directly everywhere. This is deliberate: it means LangChain can be swapped out or upgraded later without touching business logic, and it keeps the codebase's core value (the retrieval/evaluation pipeline) free of a third-party framework's opinions.
