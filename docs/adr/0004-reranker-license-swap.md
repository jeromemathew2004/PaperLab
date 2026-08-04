# ADR 0004: Reranker default swapped from Jina to BGE-reranker-v2-m3

**Status:** Accepted
**Date:** 2026-08-05

## Decision

The MVP reranker default is `BAAI/bge-reranker-v2-m3` (Apache-2.0), loaded via `sentence-transformers`' `CrossEncoder`. Jina's reranker (`jina-reranker-v2-base-multilingual`) was the originally planned default but is not used as the v1 default.

## Alternatives Considered

- **Jina Reranker v2** — mature, plugs directly into `CrossEncoder`, no custom integration code. Originally locked in `system_design_document.md` §5.
- **`mxbai-rerank-base-v2`** (Mixedbread, Apache-2.0) — also permissively licensed and viable, newer RL-trained model family, but a different/less-established dependency ecosystem than the already-adopted BAAI/FlagEmbedding family.

## Rationale

Jina's reranker is licensed CC-BY-NC-4.0 — non-commercial use only. The project's own goal (per the user) is to avoid dependencies with non-commercial licenses where practical, to maximize future flexibility and simplify open-source distribution — a publicly-hosted or even loosely-commercial future deployment would not be legally clear to run on a non-commercial-only model. `bge-reranker-v2-m3` is confirmed Apache-2.0 (Hugging Face), commercial-use-safe, and is from the same BAAI/FlagEmbedding family as the already-locked embedding models, minimizing new dependency surface and keeping one consistent model ecosystem across embeddings and reranking.

## Trade-offs

Jina's reranker remains a legitimate future optional `Reranker` implementation for users who don't need commercial-use clearance and want to compare reranker quality. No benchmarking was done in this decision to confirm `bge-reranker-v2-m3` matches or exceeds Jina's ranking quality for this project's benchmark corpus — that comparison is exactly the kind of experiment the evaluation harness (Phase 2) is built to run, once both are available as registered implementations.
