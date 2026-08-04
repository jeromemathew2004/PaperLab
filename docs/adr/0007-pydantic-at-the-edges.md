# ADR 0007: Pydantic at the edges, dataclasses inside

**Status:** Accepted
**Date:** 2026-08-05

## Decision

Pydantic validates data at the process boundary. Internal pipeline types are plain frozen dataclasses.

**Pydantic is used for:**

- YAML configuration (`configs/*.yaml` → `PipelineConfig`) and prompt files (`prompts/*.yaml` → `PromptTemplate`)
- Structured output parsed back from an LLM (citation objects, evaluation-judge scores)
- FastAPI request and response models
- Application settings and environment variables (`pydantic-settings`)
- Benchmark datasets and ground-truth label files, including `benchmarks/baseline.json`

**Pydantic is not used for:**

- `Document`, `Page`, `Section`, `TextBlock`, `Chunk`, `RetrievedChunk`, `Answer` — the objects that flow between pipeline stages

## Alternatives Considered

- **Pydantic everywhere**, including the pipeline types. This is the common default in FastAPI-centric projects and gives one consistent model style across the codebase.
- **Dataclasses everywhere**, with hand-written validation at the boundary. Zero dependency weight and full control, at the cost of writing and maintaining parsing/validation code that Pydantic already does well.

## Rationale

The two categories differ in who produced the data, and that is the only distinction that matters for validation.

Boundary data is produced by someone else: a user hand-editing a YAML file, an HTTP client, or — most importantly here — a 3B local model asked to emit JSON. Malformed LLM output is an expected operating condition, not an exceptional one, and validate-then-retry is the correct pattern for it. A mistyped `retriever:` value in a config file should fail at load with a precise message naming the field, not surface later as an obscure `KeyError` inside the registry. Pydantic is very good at exactly this.

Pipeline data is produced by this codebase, immediately after that boundary validation has already run. Re-validating it on every construction buys no safety and is not free: one paper fans out to hundreds of chunks and thousands of embedding rows, so these types sit squarely on the hot path. Frozen dataclasses with `slots=True` are meaningfully cheaper to construct and make immutability explicit, which matters because the same `Document` is read by several pipeline stages.

`PaperMetadata` is the instructive near-miss. It is parsed from an untrusted PDF, so by provenance it looks like boundary data — but its validation is semantic rather than structural: the question is not "is this field a string?" but "is this string a real paper title, or the authoring tool's leftover filename?" Pydantic cannot express that; `core/parser/metadata.py` answers it with heuristics and leaves every field optional. It therefore stays a dataclass, and callers are expected to treat its contents as hints rather than facts.

## Trade-offs

Two model idioms coexist in the codebase, so contributors must know which side of the boundary they are on. The boundary is drawn to be easy to state: **if the bytes came from outside this process, validate them with Pydantic; if this codebase built the object, use a dataclass.** The API layer converts between the two explicitly, which is a small amount of mapping code and also the point at which the internal model is deliberately decoupled from the public wire format.
