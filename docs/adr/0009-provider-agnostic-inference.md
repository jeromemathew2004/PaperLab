# ADR 0009: Provider-agnostic inference layer

**Status:** Accepted — supersedes ADR-0002 (Ollama-only)
**Date:** 2026-08-05

## Decision

The LLM layer (`core/llm/`) is provider-agnostic. Two implementations ship in
v1 behind one `LLMProvider` interface:

- **`OllamaProvider`** — the default. Local, zero metered cost, no API key.
- **`OpenAICompatibleProvider`** — any endpoint exposing the OpenAI Chat
  Completions interface, selected purely by `base_url` + `api_key` + `model`.

The second one is deliberately *not* an "OpenAI provider". It is written
against the wire protocol, not the vendor, so the same class serves OpenAI,
OpenRouter, vLLM, LM Studio, LocalAI, Together AI, Groq, Fireworks AI,
DeepInfra, and any self-hosted OpenAI-compatible server. Adding a new backend
is configuration, not code:

```yaml
llm:
  provider: openai_compatible
  base_url: https://openrouter.ai/api/v1
  api_key: ${OPENROUTER_API_KEY}
  model: meta-llama/llama-3.3-70b-instruct
```

The application therefore runs fully locally, against a free cloud tier,
against a self-hosted inference server, or against a commercial API **without
any application code change**.

## Supersedes ADR-0002

ADR-0002 locked v1 to Ollama only, so that the MVP could guarantee zero
metered inference cost. That guarantee is preserved by a different mechanism:
Ollama remains the **default** provider, so an untouched checkout still costs
nothing to run. What changes is that using a hosted endpoint is now a
first-class supported configuration rather than a post-MVP "Cloud Deployment"
phase item.

ADR-0002's reasoning was also written for a linear, single-call pipeline.
ADR-0010's multi-agent architecture changes the requirement: supervisor
routing, retrieval grading, and critique agents lean on reliable tool-calling
and structured output, and `llama3.2:3b` / `qwen3:1.7b` are small enough that
those are the first capabilities to degrade. Being able to point the same
codebase at a larger model — local or hosted, free or paid — is what makes the
agent layer testable at all.

## Interface

`LLMProvider` exposes completion, streaming, and Pydantic-validated structured
output, plus a `supports_tools` capability flag. The flag is load-bearing
rather than informational: not every model or endpoint implements tool calling,
and the orchestrator (ADR-0010) uses it to choose between real tool calling and
constrained structured-output routing, instead of failing at runtime against a
backend that silently ignores a `tools` payload.

Per ADR-0008 (library-first), the providers wrap `langchain-ollama`'s
`ChatOllama` and `langchain-openai`'s `ChatOpenAI` (which already accepts an
arbitrary `base_url`) rather than hand-rolling HTTP clients. Both yield a
LangChain `BaseChatModel`, which is exactly the type LangGraph's agent
constructors consume — so the provider layer plugs directly into the agent
layer with no adapter.

Providers register through the existing `core/registry.py`, so `provider:
ollama` / `provider: openai_compatible` resolve from YAML like every other
swappable component.

## Cost and security guardrails

Allowing hosted endpoints re-introduces the metered-cost risk ADR-0002 removed,
so the mitigations move into config and runtime rather than being structural:

- Ollama stays the default in `configs/default.yaml`; spending money is opt-in.
- API keys come from environment variables only, never committed config.
- Per-run token/call budget caps live in the orchestrator (ADR-0010).
- Existing rate limiting on LLM-calling routes (`PRD.md` §13) already applies.
- The evaluation harness records the resolved provider + model id in the config
  hash, so a metric is never silently compared across different backends.

## Alternatives considered

- **Keep Ollama-only, design agents around 3B models.** Rejected: it caps how
  autonomous the agent layer can be, and makes the multi-agent architecture's
  headline behavior (routing, grading, critique) unreliable for reasons
  unrelated to the design being tested.
- **One provider class per vendor** (OpenAI, Groq, Together, ...). Rejected as
  redundant: they are the same wire protocol behind different base URLs, so
  per-vendor classes would be near-identical files differing only in a default
  URL — precisely the duplication ADR-0008 exists to avoid.

## Trade-offs

`supports_tools` and per-endpoint quirks (some OpenAI-compatible servers
implement only a subset of the spec — streaming, JSON mode, and tool calling
vary) mean the provider cannot promise uniform behavior across every backend.
Accepted: the interface is honest about capability rather than pretending
parity, and the fallback path keeps the system functional on a reduced
backend.
