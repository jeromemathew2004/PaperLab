# ADR 0003: LangChain scope — selective use behind project-owned interfaces

**Status:** Superseded on scope by ADR-0008 (2026-08-05); PDF-loading amendment below still applies.
**Date:** 2026-08-05

## Decision

~~LangChain is used only for the Chroma vector-store integration
(`langchain-chroma`), wrapped behind this project's own `VectorStore` ABC in
`core/retrieval/vector_store/`. LangChain types never leak outside the
infrastructure layer. PDF loading, chunking, embeddings, retrieval logic,
reranking, generation, pipeline orchestration, and evaluation are all
independent of LangChain.~~

**Superseded 2026-08-05 by [ADR-0008](0008-library-first-implementation.md):**
the "adopt LangChain broadly" alternative this ADR rejected below is now the
default instead. LangChain, LangGraph, and split-out packages
(`langchain-text-splitters`, etc.) may be used anywhere they fit — chunking,
retrieval, generation — not only at the vector-store boundary. The rationale
and trade-offs originally recorded here remain accurate as a record of why the
narrow-scope decision was made at Day 1; see ADR-0008 for why it was reversed.
The PDF-loading amendment immediately below is independent of this reversal
and still holds: `pypdf` stays direct because `langchain-community`'s loader
is sunset upstream, not because of LangChain scope.

## Amendment (2026-08-05): PDF loading moved off LangChain

This ADR originally also covered `PyPDFLoader` from `langchain-community`. That package emits a deprecation notice on import — it is being sunset upstream and is no longer actively maintained — which removes the premise the original decision rested on: that using it avoided depending on code we would otherwise have to maintain ourselves.

`core/parser/loader.py` now builds on `pypdf` directly. `pypdf` was already a transitive dependency of `PyPDFLoader`, is BSD-licensed and actively maintained, and `PyPDFLoader` is a thin wrapper over it, so the change cost roughly fifteen lines and removed a sunset package from the ingestion path. Working against `pypdf` directly also gives the parser the PDF information dictionary (`/Title`, `/Author`, `/DOI`) that metadata extraction needs.

`langchain-chroma` is a separate, currently maintained integration package and is unaffected. The swap was cheap precisely because loading already sat behind the `DocumentLoader` interface this ADR mandates — which is the abstraction earning its cost.

## Alternatives Considered

- **Skip LangChain entirely** — write a bespoke PDF loader and call `chromadb` directly. Considered since Phase 1 only ever has one loader and one vector DB behind our own ABCs, so LangChain's abstraction wasn't strictly necessary to get the same result. (Now adopted for the loader half, per the amendment above.)
- **Adopt LangChain broadly** across chunking/retrieval/generation as many RAG tutorials do.

## Rationale

`system_design_document.md` §4 already scopes LangChain narrowly ("document loaders and vector-store adapters"); this ADR confirms that scope after directly weighing "skip it" against it. Using the Chroma integration avoids reimplementing well-tested, already-correct code for one specific, narrow job, while keeping LangChain a swappable implementation detail — not a load-bearing architectural dependency — for everything that constitutes this project's actual value (chunking strategy, retrieval/reranking logic, evaluation).

## Trade-offs

Slightly more integration code up front (wrapping LangChain's loader/vector-store objects behind our own types) than calling LangChain directly everywhere. This is deliberate: it means LangChain can be swapped out or upgraded later without touching business logic, and it keeps the codebase's core value (the retrieval/evaluation pipeline) free of a third-party framework's opinions.
