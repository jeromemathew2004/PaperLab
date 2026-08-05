# PaperLab

**A research-paper RAG platform built around an evaluation harness.**

Ask questions across a corpus of papers and get answers with inline citations — then
measure whether the retrieval pipeline that produced them is actually any good, and
prove it with reproducible numbers rather than vibes.

> **Status:** design complete, implementation in progress.
> Active development happens on the [`develop`](../../tree/develop) branch;
> `main` tracks stable releases. See [`docs/build-plan.md`](../../blob/develop/docs/build-plan.md)
> on `develop` for what is built and what is next.

---

## The idea

Most RAG projects pick a chunker, an embedding model, and a retriever, wire them
together, and declare victory. The interesting question — *which of those choices
actually mattered, and by how much?* — usually goes unanswered, because answering it
requires ground truth, repeated runs, and a way to swap one component without
rewriting the pipeline.

PaperLab is built the other way round. Every swappable component sits behind an
interface and registers itself under a config-file name, so a pipeline is defined by
a YAML file rather than by code:

```yaml
embedding_model: bge-small
chunking: recursive
retriever: hybrid
reranker: bge-reranker-v2-m3
llm: llama3.2:3b
```

Changing `retriever: hybrid` to `retriever: dense`, re-running the benchmark, and
comparing nDCG@10 between the two runs is a first-class operation — not a refactor.

**Retrieval-strategy comparison is the thesis.** Dense, BM25, and hybrid (reciprocal
rank fusion) are all built and all measured. Breadth elsewhere (how many embedding
models, how many vector DBs) is deliberately minimal.

## What it does

- **Question answering over a paper corpus**, with inline citations that resolve to a
  specific section and page — not just "somewhere in this PDF".
- **Literature review generation** across multiple papers: summaries, common findings,
  contradicting findings, methodology comparison.
- **Paper comparison**: similarities, differences, methodology and results, strengths
  and limitations, all citation-backed.
- **Evaluation harness**: Recall@K, Precision@K, MRR, and nDCG against a curated,
  versioned benchmark set; Faithfulness and Answer Relevancy via an LLM judge pinned
  to temperature 0, cached by `(prompt hash, model id, config hash)`, and reported as
  mean ± std over repeated runs.
- **Experiment tracking**: every run stores its pipeline configuration and its metrics,
  so configurations are comparable across runs.

## Architecture

```mermaid
flowchart TD
    UI[Next.js frontend] --> API[FastAPI]
    API --> Q[Redis + RQ job queue]
    Q --> ING[Ingestion pipeline]
    API --> RAG[Query pipeline]

    ING --> PARSE[parse → chunk → embed]
    PARSE --> VDB[(ChromaDB)]
    PARSE --> PG[(PostgreSQL)]

    RAG --> LIN[linear pipeline]
    RAG --> AG[agentic pipeline]

    LIN --> RET[retrieve] --> RR[rerank] --> GEN[generate] --> CITE[cite]

    AG --> SUP[supervisor: route intent]
    SUP --> ORCH[research orchestrator]
    ORCH --> RA[RetrievalAgent<br/>retrieve → grade → rewrite]
    ORCH --> SY[SynthesisAgent]
    ORCH --> CR[CritiqueAgent]
    RA -.-> VDB
    CR --> CITE

    RET -.-> VDB
    CITE -.-> PG

    Q --> EVAL[Evaluation pipeline]
    EVAL --> PG
```

Both query strategies are explicit LangGraph graphs, so each step is swappable and
inspectable. The `Answer` object carries not just the text and citations but the
retrieved chunks, the reranked chunks, and the final prompt — which is what makes
faithfulness scoring possible at all; agentic runs additionally persist a full
agent trace.

Keeping `linear` alongside `agentic` is deliberate: it means "does a multi-agent
pipeline actually beat a deterministic one?" is a **measured result** from the same
evaluation harness, not an assumption.

**Stack:** Python · FastAPI · LangGraph · ChromaDB · PostgreSQL · Redis + RQ ·
sentence-transformers · Ollama / any OpenAI-compatible endpoint ·
Next.js / TypeScript / Tailwind

## Design constraints

- **Runs anywhere, costs nothing by default.** The LLM layer targets the OpenAI
  Chat Completions *wire protocol* rather than any vendor, so one provider class
  covers OpenAI, OpenRouter, vLLM, LM Studio, LocalAI, Together AI, Groq, Fireworks,
  DeepInfra, or a self-hosted server — switching is a `base_url` change, never an
  application code change. Ollama is the default (`llama3.2:3b`), so a fresh
  checkout runs fully locally with no API key and no metered cost; embeddings and
  reranking are local sentence-transformers models either way.
  → [ADR-0009](docs/adr/0009-provider-agnostic-inference.md)
- **Commercial-use-safe licensing.** The reranker was swapped from Jina's
  (CC-BY-NC-4.0, non-commercial only) to `BAAI/bge-reranker-v2-m3` (Apache-2.0).
  → [ADR-0004](docs/adr/0004-reranker-license-swap.md)
- **Reduce implementation breadth, not product capabilities.** Every major feature
  ships in v1; each swappable component ships one or two implementations behind a
  clean interface. → [ADR-0006](docs/adr/0006-reduced-implementation-breadth.md)
- **Library-first over custom code.** Established libraries (LangChain, LangGraph,
  Chroma, Pydantic, `pypdf`) are preferred wherever they fit; custom implementations
  need a concrete, documented reason. Shorter, familiar code beats bespoke code doing
  the same job. → [ADR-0008](docs/adr/0008-library-first-implementation.md)
- **Multi-agent, but measured.** The query layer is a supervisor → research
  orchestrator → specialist-agent system on LangGraph. The deterministic `linear`
  pipeline is kept as a co-equal selectable strategy specifically so the evaluation
  harness can prove whether the agents help.
  → [ADR-0010](docs/adr/0010-multi-agent-architecture.md)
- **Security is in scope for v1, not deferred.** API-key auth on all endpoints, upload
  validation with checksum dedup, rate limiting on LLM-calling routes, and retrieved
  chunk content treated as untrusted data in prompts — never as instructions.

## Documentation

| Document | Question it answers |
|---|---|
| [`PRD.md`](PRD.md) | What the product is, and what ships in v1 (§5a scope lock) |
| [`system_design_document.md`](system_design_document.md) | Architecture, database schema, API contract |
| [`implementation_plan.md`](implementation_plan.md) | Phased build order and completion criteria |
| [`docs/adr/`](docs/adr/) | Why the non-obvious engineering calls were made |

## Getting started

Implementation lives on `develop` until the first release:

```bash
git clone https://github.com/jeromemathew2004/PaperLab.git
cd PaperLab
git checkout develop

uv sync --extra dev
uv run pytest -m "not integration"
```

Or, without `uv`:

```bash
python -m venv .venv && source .venv/bin/activate   # .venv\Scripts\activate on Windows
pip install -r requirements-dev.txt
pytest -m "not integration"
```

`requirements.txt` (runtime) and `requirements-dev.txt` (runtime + dev) are pinned
exports of `uv.lock`, regenerated with `uv export` rather than edited by hand — see
[ADR-0001](docs/adr/0001-use-uv.md).

Tests that download model weights or call a live service are marked `integration` and
excluded from the default run.

## Roadmap

- [x] Architecture, design docs, and ADRs
- [x] Core engine — ingestion, chunking, embeddings, vector store
- [x] Retrieval (dense / BM25 / hybrid) and cross-encoder reranking
- [x] LLM providers — Ollama, plus any OpenAI-compatible endpoint
- [x] Cited generation and the `linear` pipeline strategy (`RAGEngine.ask()`)
- [ ] Agent layer and the `agentic` pipeline strategy
- [ ] REST API and async job queue
- [ ] Benchmark dataset and evaluation harness
- [ ] Experiment tracking and pipeline builder
- [ ] Frontend
- [ ] One-command Docker Compose deployment
- [ ] *Post-MVP:* cloud deployment, semantic chunking, additional providers

## License

MIT
