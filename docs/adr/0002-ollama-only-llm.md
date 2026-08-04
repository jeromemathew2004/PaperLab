# ADR 0002: Ollama-only LLM provider for v1 (no cloud LLM)

**Status:** Accepted
**Date:** 2026-08-05

## Decision

The v1 MVP implements only `OllamaProvider` behind the `LLMProvider` interface. No cloud LLM provider (Claude, OpenAI, Gemini) is built in v1. Default local models: `llama3.2:3b`, with `qwen3:1.7b` as a comparison model. The Phase 3 experiment framework compares local models against each other rather than comparing cloud vs. local.

## Alternatives Considered

- **Claude + Ollama pair** (the original PRD §5a plan) — cloud-vs-local comparison was originally framed as part of the project's evaluation thesis.
- **Claude-only** — rejected outright; defeats the zero-cost hosting goal.

## Rationale

The project must not carry any recurring or unbounded cost, especially once hosted. Claude's API is billed per token with no cost ceiling — traffic to a hosted instance would translate directly into an open-ended bill. Ollama's models are open-weight and free to run; the only cost is compute on hardware already owned. Embeddings and reranking were already free/self-hosted, so removing the one metered component (the cloud LLM) makes the entire pipeline genuinely $0 to run.

## Trade-offs

The original "compare cloud vs. local LLM quality/latency/cost" angle from the PRD's thesis is dropped for v1. The `LLMProvider` interface remains provider-agnostic specifically so `ClaudeProvider`/`OpenAIProvider` can be added later with zero changes to `RAGEngine` or the pipeline — see the Cloud Deployment future phase (`implementation_plan.md`), which is the intended point to reintroduce a cloud LLM as an opt-in provider once metered cost is deliberately accepted.
