# ADR 0005: Local-first hosting for the MVP

**Status:** Accepted
**Date:** 2026-08-05

## Decision

The MVP is deployed locally via Docker Compose on the developer's own machine. No public cloud deployment is part of v1 scope. The architecture stays deployment-agnostic (config-driven, containerized) so a future hosted deployment doesn't require core application changes.

## Alternatives Considered

- **Rented cloud VM/VPS for the MVP itself** — would incur a predictable but real fixed hosting cost (~$8-15/mo CPU-only, ~$0.40-0.80/hr for a GPU instance), separate from any per-query LLM cost.
- **Full public cloud deployment (frontend + backend hosted, publicly reachable)** — rejected for v1; this is what "Cloud Deployment" (see `implementation_plan.md` Future Phases) covers instead.

## Rationale

Combined with a local default LLM and the permissively-licensed embeddings/reranker, local-only hosting makes the entire v1 stack genuinely $0 in marginal/recurring cost — no metered API calls, no rented infrastructure, just compute on hardware already owned. This directly satisfies the "no recurring cost" constraint driving several of the MVP's technical choices.

**Note (2026-08-05):** this originally read "Combined with ADR 0002 (Ollama-only LLM)". [ADR-0009](0009-provider-agnostic-inference.md) superseded that lock — v1 can now point at any OpenAI-compatible endpoint, including metered ones. The $0 claim above still holds for a default checkout, because Ollama remains the default provider and reaching for a paid endpoint is an explicit opt-in config change. This ADR's own decision (local-only *hosting* of the application) is unaffected.

## Trade-offs

The MVP is not internet-reachable by other users out of the box; it's a local application (or LAN-reachable at most). Concurrent-user load, uptime, and public network exposure are all explicitly out of scope until the Cloud Deployment future phase, which also reintroduces cost considerations (server rental, potentially a paid LLM) deliberately rather than by accident.
