# ADR 0010: Multi-agent architecture (supervisor → orchestrator → specialists)

**Status:** Accepted — reverses the "Agentic RAG" non-goal in `PRD.md` §5
**Date:** 2026-08-05

## Decision

The query/generation layer is a **multi-agent system built on LangGraph**, in
three layers with distinct responsibilities:

```
                      user request
                            │
                            ▼
                  ┌──────────────────┐
                  │    SUPERVISOR    │   which capability?
                  │  (routing only)  │   structured enum, no tools
                  └────────┬─────────┘
                           ▼
                  ┌──────────────────┐
                  │     RESEARCH     │   how does it execute?
                  │   ORCHESTRATOR   │   plan · shared state · fan-out
                  │                  │   budget · retries · aggregation
                  └────────┬─────────┘
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
 ┌─────────────┐   ┌──────────────┐   ┌──────────────┐
 │  RETRIEVAL  │   │  SYNTHESIS   │   │   CRITIQUE   │   specialist
 │    agent    │   │    agent     │   │    agent     │   agents
 └──────┬──────┘   └──────────────┘   └──────────────┘
        │
   retrieve → grade → rewrite? ─┐
        ▲                       │
        └───────────────────────┘
                            │
                            ▼
                  deterministic tools
        search · retrieve · rerank · fetch_metadata
              (the existing core/ modules)
```

**Supervisor** — classifies intent and routes to a capability (QA / literature
review / comparison). Decision-only, no tools, constrained to a fixed enum via
structured output. Bypassed entirely when the API route already declares intent
(`POST /v1/literature-review` knows what it is); only free-form `/v1/query`
needs it.

**Research Orchestrator** — owns *how* a task executes, which is the layer that
makes this more than a router. It decomposes a request into sub-tasks, holds
the shared `ResearchState` every agent reads and writes, fans out specialist
agents in parallel (one per paper or per theme for a literature review),
enforces the per-run budget, handles partial failure, and aggregates results.
Keeping planning and state here rather than inside the agents is what lets the
specialists stay stateless and composable.

**Specialist agents** — leaves that do one job each. `RetrievalAgent` runs the
self-correcting loop (retrieve → grade the chunks → rewrite the query and
re-retrieve when they're weak). `SynthesisAgent` turns graded chunks into prose
with inline citations. `CritiqueAgent` verifies every claim maps to a real
retrieved chunk and flags unsupported ones.

**Tools are deterministic and non-LLM**: `search_papers`, `retrieve_chunks`,
`rerank`, `fetch_paper_metadata` are thin wrappers over the already-built
`core/` modules. The agent layer sits *on top of* the retrieval engine, never
replaces it — `core/retrieval/` and `core/reranking/` remain independently
testable and independently benchmarked.

## Reversal of the "Agentic RAG" non-goal

`PRD.md` §5 listed Agentic RAG as a v1 non-goal, and §11 / `system_design_document.md`
§17 / `implementation_plan.md` "Advanced AI Features" all listed it as future
work. That is reversed by explicit product decision. The non-goal was scoped on
the assumption of a single-call linear pipeline; the product intent is now a
multi-agent system, so the agent layer is v1 scope and the linear pipeline
becomes one of two selectable strategies (below).

## The linear pipeline is retained, not replaced

`pipeline: linear` (retrieve → rerank → generate → cite) and `pipeline: agentic`
are both registered strategies, selectable from experiment config. This is not
hedging — it is what keeps the project's thesis intact and, in fact, extends it.
The evaluation harness already measures retrieval and generation quality against
a versioned benchmark; with both strategies runnable through the same harness,
"does agentic self-correction actually beat a deterministic pipeline?" becomes a
**measured result rather than an assumption**, alongside the existing
dense/BM25/hybrid comparison.

It also means a regression in the agent layer cannot silently take the whole
product down: `linear` remains a known-good path.

## Reproducibility (load-bearing, per CLAUDE.md)

Agent systems are non-deterministic by nature, and the project's evaluation
guarantees are not negotiable. Non-determinism is therefore *bounded*, not
accepted:

- Every agent LLM call runs at temperature 0, like every other judged call.
- The existing cache key `(prompt hash, model id, config hash)` is extended with
  `(agent id, turn index)` so repeated agent turns stay individually cacheable.
- The orchestrator emits a full **agent trace** — every node entered, tool call,
  prompt, and response — persisted on the `Answer` / `Job` record. This is the
  agentic analogue of the existing `final_prompt` requirement: without it,
  Faithfulness scoring over a multi-turn run is not computable.
- Hard per-run budgets (max agent turns, max tool calls, max wall-clock) bound
  both cost and variance, and make a runaway loop a bounded failure.
- Stochastic metrics keep their mean ± std over ≥3 runs reporting, which now
  also surfaces agent-path variance rather than hiding it.

## Framework choice

LangGraph, per ADR-0008 (library-first). It is already a dependency, already
the documented orchestration layer in `system_design_document.md` §4, and
`langgraph-prebuilt` (installed) supplies the agent and handoff constructors, so
the supervisor/specialist topology is configuration of a supported pattern
rather than bespoke control flow.

crewAI was considered — it models crews and roles more directly than LangGraph
does. It was not adopted because running two agent frameworks in one codebase is
exactly the readability cost ADR-0008 exists to prevent, and LangGraph already
covers the required topology while owning the graph the rest of the pipeline is
built on.

## Trade-offs

Substantially more moving parts than a linear pipeline: more LLM calls per
request (higher latency and, on a metered provider, higher cost), a genuinely
harder debugging story, and quality now depends on the model's routing and
grading reliability rather than only on retrieval. The budget caps, the agent
trace, the `supports_tools` fallback in ADR-0009, and the retained `linear`
strategy are the four mitigations. Small local models (`llama3.2:3b`,
`qwen3:1.7b`) are expected to be marginal at the supervisor and grader roles;
ADR-0009 exists so that pointing those roles at a larger model is a config
change.
