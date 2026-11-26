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

---

## Amendment (2026-08-07): named presets, Gemini, and a fallback chain

The decision above held; its *implementation* did not reach configuration. Three
gaps, found by trying to use it:

**1. The wire-protocol provider could not be pointed anywhere.**
`build_provider()` constructed `OpenAICompatibleProvider(model)` and passed no
`base_url`, so every config-driven run reached `api.openai.com` whatever was
intended. Reaching OpenRouter required writing Python. The class was
provider-agnostic; the configuration path was not.

Named presets fix it: `openrouter` and `groq` are that same class with an
endpoint and key variable bound to a registry name — no protocol code, the same
pattern `BgeSmallEmbedder` uses for a checkpoint. `LLM_BASE_URL` covers anything
else speaking the protocol (Together AI, DeepInfra, Fireworks, self-hosted vLLM /
LM Studio / LocalAI), and `openai_compatible` now *requires* it rather than
silently defaulting to OpenAI.

**2. A new vendor needed a worked example.** `GeminiProvider` is it: a class
implementing one interface, and nothing outside its module and the composition
root knows Gemini exists. Native rather than through Google's OpenAI-compatible
shim, because that shim lags on structured output — which the supervisor, the
retrieval grader and the review synthesiser all depend on — and reshapes error
responses, which would defeat the classification below. Anthropic lands the same
way.

**3. Keys were read from `os.environ` only**, while every other setting in the
project is read from the environment *and* `.env`. A key written where the
documentation says to put it was invisible. Providers now resolve credentials
through the same edge as everything else.

### Failures are classified, and only one kind cascades

Free tiers run out mid-run, so a chain of backends keeps a long evaluation
alive. But cascading on the wrong error is how a free-tier configuration starts
billing someone. So `core/llm/errors.py` splits them:

* `LLMRateLimitError` — spent quota or burst limit. **Retryable elsewhere**, and
  the only condition `FallbackProvider` moves on from.
* `LLMModelUnavailableError` — retired, renamed, or behind a paid plan. **Never
  retried**, because "this model is gone" is not a reason to try a different
  one.

Anything unrecognised is treated as *not* retryable: the failure mode is a run
that stops, never one that spends. `insufficient_quota` is classified as
unavailable rather than rate-limited for the same reason — it is a billing state
no retry clears.

`LLM_FALLBACKS` is an ordered list, and ending it at `ollama` means exhausting
every hosted free tier degrades to a slower local answer rather than to none.

### Reference models are verified, not quoted

Each provider declares one free-tier default in its own module, so no model name
appears anywhere else and `LLM_MODEL` overrides any of them. Every default was
chosen by calling it, which mattered more than expected:

| Provider | Default | Why this one |
|---|---|---|
| `ollama` | `llama3.2:3b` | local, keyless, free |
| `gemini` | `gemini-flash-latest` | an **alias**, so it cannot rot — `gemini-2.5-flash` already returns "no longer available to new users" for keys issued today, while still being listed by the models endpoint |
| `openrouter` | `nvidia/nemotron-3-ultra-550b-a55b:free` | verified free by reading `/models` pricing, not by trusting the `:free` suffix |
| `groq` | `openai/gpt-oss-120b` | **not** `llama-3.3-70b-versatile`: that answers completions fine but rejects `json_schema`, which would break every agentic path while simple QA looked healthy |

### What this bought immediately

Day 17 recorded a blocking failure: on `llama3.2:3b` a literature review came
back with **zero citations** and no common findings, and Day 18's comparison
would have hit the same wall. Re-running it unchanged against
`nvidia/nemotron-3-ultra-550b-a55b:free` produced **5 resolved citations** and
two substantive common findings.

Same corpus, same prompt, same code — one environment variable. That is this
ADR's claim demonstrated rather than asserted, and it settles the Day-17
question: the tension was the model's instruction-following, not the design.
