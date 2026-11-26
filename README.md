# PaperLab

**An AI research platform for working with scientific literature — and for measuring
whether it actually works.**

Ingest a corpus of papers, ask questions across it and get answers with inline
citations, generate literature reviews and paper comparisons, then prove the pipeline
that produced them is any good with reproducible numbers rather than vibes.

Retrieval-augmented generation is the engine at the centre, not the product. Around it
sit ingestion, retrieval, reranking, evaluation, literature synthesis, paper
comparison, experiment tracking, and an agentic research layer — each a subsystem with
its own interface, and each swappable and independently measurable.

---

## The idea

Most RAG projects pick a chunker, an embedding model, and a retriever, wire them
together, and declare victory. The interesting question — *which of those choices
actually mattered, and by how much?* — usually goes unanswered, because answering it
requires ground truth, repeated runs, and a way to swap one component without
rewriting the pipeline.

That question is the reason this is a platform rather than a pipeline. Answering it
needs a curated benchmark corpus, an evaluation harness, experiment tracking, and a
way to reconfigure the engine without touching code — which is most of a research
platform already. Once those exist, the same machinery supports the work researchers
actually want (literature reviews, paper comparison, agentic multi-step research)
rather than only question answering.

So every swappable component sits behind an interface and registers itself under a
config-file name, and a pipeline is defined by a YAML file rather than by code:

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

## Subsystems

Each is a separate module with its own interface, testable and measurable on its own.

| Subsystem | Does |
|---|---|
| **Ingestion** | PDF validation, parsing, section detection, chunking, embedding, dual-store persistence |
| **Retrieval** | Dense, BM25, and hybrid (RRF) strategies behind one interface |
| **Reranking** | Cross-encoder second-stage ranking over the retriever's shortlist |
| **Inference** | Provider-agnostic LLM access — local or any OpenAI-compatible endpoint |
| **Generation** | Cited answers via a configurable pipeline strategy |
| **`rag` CLI** | One entry point over every subsystem — `ingest`, `ask`, `worker`, `benchmark` |
| **Agentic research** | Supervisor → orchestrator → specialist agents, with self-correcting retrieval |
| **REST API** | Versioned endpoints, API-key auth, rate limiting, async jobs, SSE streaming |
| **Literature synthesis** | Multi-paper reviews: common findings, contradictions, methodology comparison |
| **Paper comparison** | Structured side-by-side analysis, citation-backed |
| **Evaluation** | Recall@K, Precision@K, MRR, nDCG, Faithfulness and Answer Relevancy against a versioned benchmark corpus |
| **Experimentation** | Config-defined runs with stored metrics, comparable across runs |
| **Web frontend** | Upload, browse, and ask your papers from the browser — see [below](#web-frontend) |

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

## Web frontend

A Next.js interface over the REST API: upload a PDF and watch it index, ask a
question and get a streamed, cited answer, or generate a multi-paper literature
review — all from the browser, no `rag` CLI required.

- **Paper library** — upload (button or drag-and-drop), live indexing status, delete,
  and a click-through PDF viewer for the original file.
- **Cited Q&A chat** — streamed token-by-token, with inline numbered citation chips
  that open the exact source passage (page, section, text) in a side panel, and a
  Stop button that interrupts generation mid-stream.
- **Literature review mode** — name a topic, watch the review run as a background
  job, then read the full structured document (summary, common findings,
  contradictions, methodology comparison, per-paper contributions) in a wide
  reading panel built for long-form output.
- **Paper comparison** — pick a set of papers from the library, optionally set a
  focus, and get the same kind of structured, citation-backed document.
- **Experiments page** — list and inspect past evaluation runs, launch a new one
  against any registered retriever/reranker/pipeline combination, and read the
  resulting metrics; an agent-trace viewer surfaces the full supervisor →
  orchestrator → specialist-agent trace behind an `agentic`-pipeline answer.
- **Light and dark themes**, keyboard-accessible throughout, responsive down to
  mobile.

```bash
cd frontend
npm install
npm run dev          # http://localhost:3000, talking to the API at :8000
```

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
Next.js / TypeScript / Tailwind · Docker Compose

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
- **Local-first, escalating only where measured.** A pipeline can run on two
  providers: a small local model grades retrieved passages and rewrites queries —
  most of the calls an agentic question makes, and measurably as good as a cloud
  model at it — while routing, planning, synthesis and critique escalate. Three
  cloud calls per question instead of seven.
  → [ADR-0011](docs/adr/0011-local-first-tiered-inference.md)
- **Extraction is measured, not assumed.** Bibliographic extraction has a
  versioned ground-truth dataset built from real papers, a per-field scorer, and
  a regression gate in the normal test run — because the defects that reached
  user-facing output were invisible to a suite built from invented fixtures.
  → [ADR-0012](docs/adr/0012-metadata-extraction-is-evaluated.md)
- **Security is in scope for v1, not deferred.** API-key auth on all endpoints, upload
  validation with checksum dedup, rate limiting on LLM-calling routes, and retrieved
  chunk content treated as untrusted data in prompts — never as instructions.
- **Every request is logged and correlated.** JSON-structured logs, one object per
  line, each carrying a `request_id` — generated or honored from an incoming
  `X-Request-ID` header — so one request's whole lifecycle, across whichever `core/`
  modules it touches, greps out as a single set even under concurrent traffic.

## Documentation

| Document | Question it answers |
|---|---|
| [`PRD.md`](PRD.md) | What the product is, and what ships in v1 (§5a scope lock) |
| [`system_design_document.md`](system_design_document.md) | Architecture, database schema, API contract |
| [`implementation_plan.md`](implementation_plan.md) | Phased build order and completion criteria |
| [`docs/adr/`](docs/adr/) | Why the non-obvious engineering calls were made |

## Getting started

Clone the repository and check out `develop`, where the implementation lives:

```bash
git clone https://github.com/jeromemathew2004/PaperLab.git
cd PaperLab
git checkout develop
```

### Run the whole platform with Docker Compose

The fastest way to see it working end to end — frontend, API, worker, Postgres and
Redis, one command:

```bash
docker compose up --build
```

Open `http://localhost:3000`. No `.env` is required to start: every setting falls
back to its built-in default (Ollama, `dense` retrieval, `bge-small`, `linear`
pipeline, auth disabled), the same defaults a bare checkout uses outside Docker.
Answering a question needs an Ollama daemon reachable on the *host* — the compose
file deliberately runs no `ollama` container of its own (ADR-0005) — everything
else needs nothing installed beyond Docker itself.

There is no standalone `chromadb` service either: the vector store is embedded and
on-disk, shared between the `api` and `worker` containers via a named volume, the
same arrangement local dev already uses across two OS processes. Both deviations —
and the one small `core/` change (`OLLAMA_BASE_URL`) that makes the host's Ollama
reachable from inside a container — are recorded in
[ADR-0005](docs/adr/0005-local-first-hosting.md).

`API_PORT` / `WEB_PORT` (default `8000` / `3000`) can be overridden in `.env`;
change both together and rebuild (`docker compose up --build`) rather than reusing
an existing build with different ports — the frontend bakes the API URL in at
build time.

### Run it directly, for development

```bash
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

## Using it

`rag` is the developer interface to every subsystem. Commands delegate to the same
services the REST API calls, so there is one implementation of the platform's
behaviour rather than one per surface.

```bash
rag ingest datasets/papers          # a PDF, or a directory searched recursively
rag ask "How does self-attention handle long-range dependencies?" --timing
```

`rag ask` prints the answer, then the passage behind each citation — page, section
and source paper — because an answer whose citations you cannot inspect is the thing
this platform exists to stop people trusting. `--show-prompt` prints the exact prompt
the model received.

Configuration is a `.env` file, environment variables, or flags — flags beat
variables, variables beat the file, the file beats the defaults in code:

```bash
cp .env.example .env      # then set a real DATABASE_URL
```

**[`.env.example`](.env.example) is the full reference**: every variable the
platform reads, each commented with its default and the reason it is that
default. The ones you are most likely to change:

| Variable | Default | What it is |
|---|---|---|
| `DATABASE_URL` | local Postgres | Papers, chunks and jobs. The one value that must be set. |
| `PAPERS_DIR` | `datasets/papers` | Source PDFs. Git-ignored. |
| `CHROMA_DIR` | `data/chroma` | Vector index. Git-ignored, like everything under `data/`. |
| `EMBEDDING_MODEL` | `bge-small` | Must match what the index was built with. |
| `RETRIEVER` | `dense` | `dense`, `bm25` or `hybrid`. Hybrid needs PostgreSQL. |
| `LLM_PROVIDER` | `ollama` | `ollama`, `gemini`, `openrouter`, `groq`, or `openai_compatible`. |
| `LLM_MODEL` | provider default | Unset uses that provider's verified free-tier model. |
| `LLM_HEAVY_PROVIDER` | unset | Optional second provider for routing, planning, synthesis and critique. Unset means one provider serves everything; set it and `LLM_PROVIDER` becomes the light tier that keeps retrieval grading local. |
| `LLM_HEAVY_MODEL` | provider default | Model for the heavy tier. |
| `PIPELINE` | `linear` | `linear` or `agentic` — the two selectable strategies. |

Both directories are created on first run. Ingestion needs PostgreSQL and Ollama;
`rag ask` needs the index and Ollama, but no database.

`rag benchmark` scores the platform against its datasets: `metadata` reports
extraction accuracy per field over 10 real papers (offline — no database, model
or network); `generate` builds retrieval ground truth over the indexed corpus;
`inspect` names the queries a human should validate; `evaluate` scores a
pipeline configuration against the labelled benchmark (Recall@K, Precision@K,
MRR, nDCG, Faithfulness, Answer Relevancy); `export-corpus` snapshots a
benchmark for CI's regression gate.

## License

MIT
