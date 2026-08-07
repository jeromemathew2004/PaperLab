# ADR 0011: Local-first tiered inference

**Status:** Accepted — refines ADR-0009 (provider-agnostic inference)
**Date:** 2026-08-07

## Decision

A pipeline may run on **two** providers rather than one, chosen per role:

- **Light tier** (`llm_provider` / `llm_model`) — retrieval grading and query
  rewriting. Local Ollama by default.
- **Heavy tier** (`llm_heavy_provider` / `llm_heavy_model`) — intent routing,
  task planning, synthesis, critique.

The heavy tier is **optional and unset by default**. Unset, one provider serves
everything and behaviour is exactly as before, so an untouched checkout still
runs locally at zero cost with no key.

## Context

ADR-0009 made the backend a config choice, and `core/services.py` already
carried a note that pointing the grader and the planner at different models was
"a real deployment option" awaiting a second set of provider settings. Two
things then made it worth building.

**Free tiers are small in the dimension this project consumes.** Groq's free
developer tier allows 8000 tokens per minute on `openai/gpt-oss-120b`. A QA
prompt on this corpus (102 chunks, median 211 tokens) carries ~1.3K input
tokens, so the ceiling is about six questions a minute — and a whole-corpus
20K-token prompt is refused outright with `413`. Gemini's free tier is more
generous but per-model and exhaustible; it was in fact exhausted during the
measurements below.

**A small local model is not uniformly worse — it is worse at specific things.**
Measured against `llama3.2:3b`, the largest model that fits a 4GB RTX 3050, on
this corpus:

| Role | Local 3B | Cloud | Calls per question |
|---|---|---|---|
| Retrieval grading | **3/3 labelled** | 3/3 labelled | up to 9 |
| Intent routing | 6/8 labelled | 8/8 labelled | 1 |
| Cited synthesis | 1 citation, 164 chars | 5 citations, 719 chars | 1 |

Grading is a constrained judgement — "do these passages answer this question?"
— returning one boolean. The 3B model matched the cloud answer on every labelled
case and was faster doing it (1.71s against 3.18s), because the round trip
dominates. It is also, by a wide margin, where the calls are: one per task per
attempt, so most of an agentic run.

The two roles it is measurably bad at are both single calls. It confused
`comparison` with `qa`, which routes an entire request down the wrong pipeline,
and its "cited" answer was 164 characters carrying one citation where the cloud
model produced five.

## Consequences

A live agentic question with the split configured made **3 cloud calls and 4
local ones** where previously all 7 were cloud, and the local grader correctly
returned "insufficient" twice, driving the self-correction rewrite it is there
to drive.

The saving scales with the agent layer: the more the retrieval loop iterates,
the larger the fraction of work that stays local.

**This is a wiring decision, so it is tested as wiring.** Getting it backwards —
grading on the heavy tier, synthesis on the light one — would be both more
expensive and worse while still returning a plausible answer, which no
answer-level assertion would catch. `tests/unit/test_provider_tiers.py` asserts
which tier each agent holds.

**Both tiers share one fallback chain.** `llm_fallbacks` wraps whichever tier is
built, because the heavy tier makes the call the answer depends on and is the
one that must not die on a rate limit.

**When no heavy tier is configured the two tiers are the same object**, not two
equivalent ones — a provider holds a lazily-built chat model, and `OllamaProvider`
probes the daemon once per instance for `supports_tools`, so duplicating it would
add a round trip to the default path.

### Rejected: escalate on quality rather than by role

Trying local first and retrying on the cloud when the answer is poor needs a
judge to decide "poor". That judge is itself a model call, on the tier being
chosen, and would cost more than it saves — while making every answer's
provenance depend on a threshold nobody can tune without a benchmark. Role-based
routing is static, inspectable, and testable.

### Rejected: per-agent provider configuration

Naming a provider per agent (`supervisor.provider`, `critique.provider`, …) is
more flexible and was not built. Two tiers cover the measured split; a
seven-field configuration would be flexibility nobody asked for, and every
additional field is one more way for a deployment to be quietly misconfigured.

## Related

- Groq reports its tokens-per-minute ceiling as **413, not 429**. Classifying
  413 as retryable (`core/llm/errors.py`) was required for escalation to work at
  all — before it, a fallback chain gave up on the exact condition it exists to
  survive.
