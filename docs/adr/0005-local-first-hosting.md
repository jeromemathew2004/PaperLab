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

## Amendment (2026-08-09): the Docker Compose stack, as actually built

This ADR's original text described the intended shape before `docker-compose.yml` existed. Now that it does (Day 27), two deliberate deviations from a literal "frontend, backend, chromadb, postgres, redis" reading came out of that build and are recorded here because they are exactly the kind of call this ADR governs, not because the decision itself changed:

- **No standalone `chromadb` service.** `core/retrieval/vector_store/chroma.py` was only ever built on `langchain_chroma.Chroma(persist_directory=...)` — an embedded, on-disk client, never an HTTP client to a running server. Adding a server mode is a real `core/` change, not a packaging one, so it stayed out of scope for this day. Embedded Chroma already runs as two OS processes sharing one directory in local dev (the API and `rag worker`); a `chroma-data` volume shared between the `api` and `worker` containers is that same arrangement, verified live by ingesting a real paper through the containerized worker and reading it back through the containerized API.
- **No `ollama` service.** The stack reuses whatever Ollama the host already runs, via `host.docker.internal`, rather than running a second copy inside Docker with its own multi-gigabyte model pull — consistent with this ADR's own local-first, zero-marginal-cost rationale above, just applied one layer down to the container boundary. This forced one real, small `core/` change: `OllamaProvider`'s base URL had been hardcoded with no settings override at all (unlike `OpenAICompatibleProvider`'s `LLM_BASE_URL`), which would have made the documented default provider silently unreachable from any container. Closed with `AppSettings.ollama_base_url` (env `OLLAMA_BASE_URL`), additive and defaulting to the pre-existing hardcoded value, so it changes nothing for a non-Docker checkout.

Both were verified live, not just built: a fresh Postgres volume migrated from empty, a real PDF uploaded through the containerized API was ingested by the containerized worker and became askable, and the resulting answer's `metadata.provider: "ollama"` confirmed the container reached the host's daemon rather than failing over to something else. Full account in `PROGRESS.md`'s Day 27 entry.
