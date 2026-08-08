# 30-Day Build Plan

The day-by-day schedule for the initial full-scope MVP. `implementation_plan.md`
defines *what* each phase contains and in what dependency order; this file maps
those phases onto calendar days and records the current position.

## Branches

- **`develop`** — every development commit lands here, and it is pushed to GitHub
  as the working branch (off-machine backup). This is the source of truth for the
  build, and the **only** branch that carries the planning and process documents.
- **`main`** — the repository's default branch and public face. Today it holds
  only `README.md` and `LICENSE`, on an orphan commit with no shared history with
  `develop`. At release it gains the **shipped code and nothing else**.

### What `main` must never contain

The planning and process documents stay on `develop` permanently. They are how
the project was built, not what was built, and the public branch is not the place
for them:

`CLAUDE.md` · `PROGRESS.md` · `PRD.md` · `system_design_document.md` ·
`implementation_plan.md` · `suggested_model_architecture.md` · `docs/`

`docs/` is excluded **entirely**, ADRs included. Anything on `main` that wants to
reference an ADR links to it on `develop` with a `../../blob/develop/…` URL, the
way the README's build-plan link already does.

### Releasing to `main`

Because of the exclusion list, releasing is **not** a merge or a force-push —
`git push --force origin develop:main` would publish every document above and is
specifically the wrong command here. Instead, copy the allowed paths onto `main`
explicitly. An allowlist, not a delete-list: a file added later is off `main`
until someone consciously adds it.

```bash
git checkout main
git checkout develop -- \
  core/ api/ frontend/ tests/ configs/ prompts/ docker/ alembic/ \
  pyproject.toml uv.lock requirements.txt requirements-dev.txt alembic.ini \
  .python-version .gitignore .gitattributes .github/
git status              # confirm nothing from the exclusion list is staged
git commit -m "Release v1"
```

`prompts/` is on the list for the same reason `alembic/` is: it is content the
code loads at runtime, not documentation. `core/generation/prompts.py` resolves
`prompts/qa.yaml` relative to the repository root, and it sits outside the
`core` package (and so outside the built wheel) deliberately — prompts are
versioned and reviewed as text. Shipping the code without them leaves every
query raising `PromptError` on a checkout that otherwise looks complete.

`alembic/` and `alembic.ini` travel together and neither is optional: PostgreSQL
is required, the schema is created by migrations rather than `create_all`, and
the Alembic CLI reads `script_location` from the ini file at the repository
root. Shipping the directory without the ini leaves `alembic upgrade head`
broken, which is the same defect one step removed.

`README.md` and `LICENSE` are deliberately absent from that list: `main` owns its
own README (a landing page, not the development one), so copying `develop`'s over
it would be a regression.

**Outstanding fix on `main`:** its README links to `PRD.md`,
`system_design_document.md`, `implementation_plan.md` and four ADRs using
*relative* paths. Those files are not on `main` and never will be, so the links
are already broken there. Repoint them at `develop`
(`../../blob/develop/PRD.md`, and so on) the way the build-plan link on line 11
already does. Worth doing before Day 29 — it is a visible defect on the
repository's landing page.

Do not release until the full feature set is usable end to end.

---

## Current position

**Last completed (partial, resume here):** Day 26, in progress. Paper
comparison shipped and is verified live: a composer icon opens a picker
dialog over the paper library (2-10 ready papers, an optional focus), and a
completed comparison renders inline and in the wide reading panel, citation
chips and all -- tested through the real browser, including following a
citation chip to its exact source passage. `PaperContribution`/`Critique` in
`lib/types.ts` are now shared between the review and comparison payloads
rather than duplicated under review-specific names.

The experiments/metrics page is **groundwork only, not a working page**:
`lib/types.ts` (`Experiment`, `Evaluation`, `ConfigResponse`),
`lib/api/experiments.ts` + `config.ts`, `use-experiments.ts` + `use-config.ts`,
`ExperimentRunWatcher` (resolves via a job's `result_ref`, unlike review/
compare's embedded-document jobs, because an experiment is a persisted
entity with its own `GET /v1/experiments/{id}`), and `NewExperimentDialog`
(retriever/reranker/pipeline options read from `GET /v1/config`'s `available`
map, not hardcoded) all exist and typecheck/lint clean, but nothing imports
them yet. **Next session starts with:** the experiment list/row view, a
detail panel rendering `Evaluation.metrics` (scalar retrieval metrics vs.
mean±std stochastic ones -- `faithfulness_mean`/`_std`/`_observations` etc.,
see `core/evaluation/experiment.py:246-258`), the `/app/experiments` route,
and nav in `app/app/layout.tsx` to reach it from `/app`. The agent-trace
viewer (also Day 26) has not been started at all -- the trace is already
persisted on `Answer`/`Job`, this is purely a rendering surface.

Also fixed this session: a real worker-deadlock bug found while verifying
the literature review live -- two duplicate `rag worker` processes had
wedged the job queue, and a stuck job looks identical to a slow one at
`GET /v1/jobs/{id}`; the tie-breaker was whether Ollama was still being
called at all. See `PROGRESS.md`'s Days 23-25 entry for the full account,
plus the Impeccable audit findings from the same session.

**Previously:** the two real Days 20-21/22 gaps -- judge-response
caching and mean±std over repeated runs (`PRD.md` §9), and a full-pipeline
experiment so `linear` vs `agentic` is a measured comparison rather than an
assumption. See the "Done" entry below for the design (agreed with the user
across several refinements) and the live-verification numbers, including a
self-caught methodology error (a two-process cache-reuse check that could
never have worked, corrected to a single-process one that did). **1226 unit
tests green**, all four gates clean.

**Previously:** `POST /v1/papers/{id}/reindex`. Two operations behind one
job-based endpoint (`core/reindex.py`) -- see "Not yet started" below for why
they are not one, and why the endpoint ended up broader than
`system_design_document.md` §7's original one-line spec (now updated to
match). Live-verified against the real dev database: the Attention paper's
row (title `None`, year 2014 -- the exact defect "Current position" recorded
after Day 10) now reads `'Attention Is All You Need'`, 2017, its full author
list, 45 chunks, `ready`; dense retrieval against its refreshed vectors still
finds the right passage. **1201 unit tests green**, all four gates clean.

**Previously:** Out of schedule — the CI evaluation-regression gate.
`core/evaluation/regression_gate.py`, `rag benchmark export-corpus`,
`benchmarks/retrieval/corpus_v1.json`, `benchmarks/baseline.json`, and a real
`evaluation-gate` job in `.github/workflows/ci.yml` replacing the stub. See the
"Not yet started" block below for what this closes and **the validation-coverage
caveat that makes the recorded baseline provisional**; **1177 unit tests green**
in the default run (11 new for this module) plus 2 new `integration`-marked
tests verified locally, all four gates clean.

**Previously:** Day 19 — the retrieval benchmark and the corpus coverage
report. See the Day 19 block below; **1064 unit tests green**, all four gates
clean.

**Previously:** Days 15-16 — the FastAPI layer. `api/` in the conventional
shape (`routers/`, `schemas/`, `middleware/`, `exceptions/`, `services/`,
`dependencies.py`, `config.py`), the `Job` table and migration `0002_job`,
`core/jobs.py` + `core/tasks.py` on Redis/RQ, and `rag worker`. Plus `.env.example`
and the two configuration defects finding real credentials exposed, then the
retrieval gap closed. **821 green**, 125 files type-checked, and all 27
`postgres`-marked tests passing locally.

Endpoints: `GET /v1/health`, `/v1/ready`, `/v1/config`;
`POST /v1/papers/upload` (202 + job id), `GET /v1/papers`, `/v1/papers/{id}`,
`/v1/papers/{id}/chunks`, `DELETE /v1/papers/{id}`; `POST /v1/query` (JSON or
SSE); `GET /v1/jobs/{id}`. `POST /v1/papers/{id}/reindex` from
`system_design_document.md` §7 is **not** built — it needs the re-embedding path
an embedding-model switch implies, and nothing calls it yet.

✅ **Checkpoint met, end to end against live services.** With PostgreSQL 18,
Redis and Ollama running, and two real papers (*Attention Is All You Need*,
*BERT*) uploaded through the API:

- `POST /v1/papers/upload` → `202` and a job id; the file stored under its
  SHA-256, never the uploaded name.
- `GET /v1/jobs/{id}` → `queued` → `succeeded` in ~15s, `result_ref` naming the
  paper the worker created. The RQ worker did the work in a separate process.
- Postgres holds 2 papers, 102 chunks, 1 index version, 2 jobs; Chroma holds the
  vectors; `/v1/ready` reports `{"database":"ok","queue":"ok"}`.
- `POST /v1/query` → **a cited answer from a real paper**: a question about
  self-attention's complexity answered with `[2]`, resolving to page 6 of the
  Attention paper — the passage that genuinely discusses it.
- SSE streaming verified: repeated `token` events reassembling to the answer,
  then one `done`.
- **The agentic strategy verified live too**, via `rag ask --pipeline agentic
  --trace`. The trace shows the whole machinery working: the planner decomposing
  into 3 sub-tasks, three retrieval agents fanning out, **two of them grading
  their own retrieval insufficient and rewriting the query**, the merge capped at
  5 passages, synthesis citing 2 of them, and the critic returning
  `supported=false` with one unsupported claim. Every Day 13-14 decision is
  visible in that trace and behaving as designed.

Three findings from that run, each traced to its actual cause rather than
attributed to "the small model" by default. Only one of the three is the model.

1. **Metadata extraction is a heuristic bug, not a model limit** — no LLM touches
   it. BERT parsed perfectly; the Attention paper did not, for two reasons that
   were both confirmed by inspection:
   - Its embedded PDF metadata is *entirely empty* (`/Title` and `/Author` are
     `''`), so there is nothing to read there.
   - The title **is** in the text layer, at line 3 of page 1 — but lines 0-2 are
     Google's "permission to reproduce" banner, which the title heuristic meets
     first.
   - `_year` (`core/parser/metadata.py:190`) returns the **first** year matching
     on page 1. That page contains 2014, 2017 *and* 2023; it returns 2014, and
     the paper is 2017. First-match-wins is the defect.

   Fixes are ours: skip publisher boilerplate before looking for a title, and
   choose the year nearest a venue or submission pattern rather than the first
   one seen.

2. **The planner paraphrasing is mostly the model, partly us.** It split "what is
   masked language modelling?" into *masked language modeling* / *language model
   masking* / *masked language models* — three searches for one question.
   `prompts/research_plan.yaml` explicitly says to split only where a question
   has genuinely separate parts and that returning it unchanged is right for
   most questions; a 3B model does not hold that instruction. But `_clean_tasks`
   also only drops *exact* repeats, so near-duplicates survive a check that a
   case-folded, token-sorted comparison would catch regardless of model.

3. **The complexity answer was a retrieval failure plus a misattribution** —
   diagnosed by inspection rather than assumed, and the diagnosis moved twice
   before the evidence settled it:
   - Table 1 extracts from the PDF **cleanly** — correct rows, correct columns.
   - It lands inside chunk 21, whose opening is about learned embeddings and the
     softmax, so that chunk's single vector represents *that*, not the table.
   - Dense retrieval therefore **never surfaced it**. Measured directly
     afterwards on the same query: `dense` does not retrieve Table 1; `bm25`
     and `hybrid` both do.
   - What dense *did* retrieve was a page-7 passage reading
     `considerably, to O(k · n · d + n · d2)` — describing **convolutional**
     layers. That is character-for-character the figure the model reported for
     self-attention.

   So the model was not answering from memory. It was grounded in a real
   retrieved passage and **attributed it to the wrong subject** — a faithfulness
   failure that citation checking cannot catch, because the citation is genuine.
   That is the model's share, and it is what an LLM-judged Faithfulness metric
   exists to measure. The larger share is ours: **a table buried inside a chunk
   about something else is invisible to dense retrieval**, which is a chunking
   question (tables may deserve their own chunks) and the sharpest possible
   argument for shipping hybrid retrieval — now done.

**Two configuration defects were found and fixed in the process** — see the
`.env` note below.

Decisions worth not re-litigating:

- **`api/` owns HTTP and nothing else.** Every router resolves its dependencies
  through `core/services.py`, the composition root the CLI already uses, so
  there is one implementation of the platform's behaviour rather than one per
  surface. `api/services/` holds only what exists *because* the request arrived
  over HTTP — writing an `UploadFile` to disk, framing SSE events — never what
  happens to a paper afterwards.
- **An upload is stored under its checksum, never its filename.** An uploaded
  name is attacker-controlled (`../../etc/x`, a Windows device name, 4000
  characters); deriving the path from the SHA-256 removes every one of those
  questions at once and makes storage naturally deduplicated. The original name
  is recorded on the job. The size limit is enforced *while reading*, because
  `UploadFile` does not know its length in advance and `Content-Length` is a
  claim, not a fact — and a rejected upload leaves nothing on disk, since one
  that consumed storage anyway is a denial-of-service primitive.
- **Auth is middleware, not a dependency.** A dependency has to be remembered on
  each new route, and forgetting produces an unauthenticated endpoint that looks
  exactly like an authenticated one. Middleware inverts the default: a new route
  is protected, and exempting one is a deliberate edit. Health and the docs are
  the only exemptions — a probe that needs a secret fails during exactly the
  incident it exists to detect.
- **Rate limiting applies only to LLM-calling routes**, outside the auth
  middleware so an unauthenticated flood is refused by the cheap counter. Fixed
  window, in process memory, per the pre-agreed triage order; its two known
  weaknesses (the window boundary, and per-worker rather than per-cluster
  counting) are recorded in the module rather than left to be discovered.
- **The job row is written before the work is enqueued.** Redis is a cache that
  can be flushed and a finished RQ job expires, so Postgres is the record and
  Redis carries the work. The reverse order also has a window in which a fast
  worker finishes a job that has no row to record it against.
- **Streaming re-slices one answer rather than running a second pipeline.** A
  streamed answer and a non-streamed one are then identical — same passages,
  same prompt, same text — which is what stops the evaluation harness measuring
  one thing while users receive another. Citations cannot stream (a marker
  resolves only once written), so they arrive in a terminal `done` event, and a
  failure after the 200 has been sent becomes an `error` event rather than a
  status code that can no longer be corrected.
- **Delete removes the vectors first, then the row.** The reverse leaves
  passages retrieval still finds attributed to a paper that no longer exists —
  invisibly wrong. This order leaves a paper whose vectors are gone, which reads
  as "nothing found": visibly wrong, and repairable by re-ingesting.
- **An unreachable database is a 503, not a 500** — found by running the server
  against a Postgres that refused the password. It is not a bug in this process,
  and the driver's message (host, port, user) is deliberately not returned.
- **`.env` has to be read by *every* settings class, and this was not true.**
  `DatabaseSettings` was the only one of four without `env_file=".env"`, so a
  `DATABASE_URL` written there was silently ignored in favour of the built-in
  `postgres:postgres` default — surfacing as an authentication failure against a
  file that looked correct, and taking `alembic upgrade head` with it since
  `alembic/env.py` resolves through the same class. A missing `env_file` does not
  raise; it falls back to something plausible. `tests/unit/test_settings.py`
  now pins the declaration *and* the behaviour, because neither is visible at a
  call site.
- **A driverless `postgresql://` is upgraded to psycopg 3.** That scheme is what
  psql, pgAdmin and most hosts emit; SQLAlchemy otherwise selects psycopg2 and
  fails with `ModuleNotFoundError: No module named 'psycopg2'` — a package this
  project does not install and never will, which makes it close to the least
  actionable error a config mistake can produce. An explicit `+driver` is left
  alone: overriding a stated intent would hide a real disagreement about what is
  installed. A non-PostgreSQL URL is refused at configuration time, since there
  is no SQLite fallback to degrade into.

**Previously (Day 14):** the supervisor, the research orchestrator, and
`agentic` registered alongside `linear`. `core/trace.py`, `Answer.trace`,
`AgenticPipeline`, `core/services.py` building either strategy, and
`rag ask --pipeline agentic --trace`. 706 tests green.

✅ **Checkpoint met, structurally.** The same question is answerable through
both strategies through one interface: `RAGEngine` holds a `PipelineStrategy`,
`build_pipeline()` returns either from one setting, and the CLI switches with a
flag. The trace travels on the `Answer` — persisted to a table once the `Query`
row exists (Day 22), returned by the API from Days 15-16.

Decisions worth not re-litigating:

- **`TraceEvent` lives in `core/trace.py`, not in `core/agents/`.** An `Answer`
  carries a trace, so putting the type under `core/agents/` would make
  `core/generation/` import the agent package to describe its own audit record.
  That is the wrong direction and it would quietly break the triage order's last
  resort: shipping `linear` alone has to mean *not importing* the agent package,
  not unpicking it from one. `core/agents/state.py` re-exports the name so
  agent code still reads as if it owned it.
- **Merging is round-robin across findings, capped at `DEFAULT_TOP_N`.**
  Concatenating in task order would let the first sub-task fill the prompt and
  the last contribute nothing, which makes decomposition actively *harmful* —
  the question answered from a subset of one part of itself. The cap is the
  linear pipeline's own width, so a single-task agentic run shows the model
  exactly as many passages as `linear` does and the comparison stays about
  which passages were found rather than how many were shown.
- **A failed sub-task is a `Finding` with an `error`, not an exception.** One
  branch raising must not lose the others' work, so the fan-out node catches and
  the answer is built from what succeeded, with `partial` on the answer metadata
  saying so. The single exception is `LLMUnavailableError`, which is re-raised:
  synthesis needs the same provider, so swallowing it would produce a confident
  answer about nothing.
- **The deadline can skip retrieval and critique, never synthesis.** A run that
  times out into silence is not a result; a late answer is.
- **`build_pipeline()` is a table of builders, not `registry.get(...)()`.** The
  registry resolves a name to a *class*, and the two classes take entirely
  different constructor arguments — one a retriever and a provider, the other an
  orchestrator holding three agents. Assembling them is the composition root's
  job. The registry still owns the vocabulary, so an unknown name is reported
  against the list configuration is validated by, and a test pins that the
  builder table and the registry never drift apart.
- **The supervisor is built but not yet branched on.** Two of its three
  destinations do not exist (literature review Day 17, comparison Day 18). It
  classifies and the classification is recorded; every request is still served
  through the QA path. That is honest — the user gets a cited answer to what
  they asked — where refusing a request the platform could partly serve is not.
- **`linear` stays the default.** It is the known-good path and costs one model
  call; `agentic` costs several and is the thing being measured against it.

**Still unverified against a real model**, exactly as after Day 13: every agent
test scripts the provider, so what is proven is control flow, not whether a 3B
model plans, grades or reviews sensibly. That is a Day 20-21 measurement.

**Previously (Day 13):** `core/agents/`: the shared `ResearchState` and
`TraceEvent`, the two tools that genuinely wrap something (`search_papers`,
`fetch_paper_metadata`), and the three specialist agents — `RetrievalAgent`
(retrieve → rerank → grade → rewrite, as a LangGraph loop), `SynthesisAgent` and
`CritiqueAgent`. Three new prompt files. 73 unit tests; 618 green overall.

Decisions worth not re-litigating:

- **Two of ADR-0010's four tools are the interfaces themselves.**
  `retrieve_chunks` and `rerank` *are*
  `Retriever.retrieve` / `Reranker.rerank`, called directly by the agent that
  needs them. A function forwarding its arguments to one method and returning
  the result unchanged is indirection with a docstring; the ADR's actual
  requirement — tools are deterministic wrappers over the existing modules
  rather than a parallel implementation — is met by calling those modules.
  `search_papers` and `fetch_paper_metadata` are in `tools.py` because they do
  wrap something: lifting a chunk ranking to a paper ranking, and owning the
  session so an ORM row never escapes into an agent that would touch a detached
  attribute three nodes later.
- **`search_papers` ranks a paper by its single best chunk, not by hit count.**
  Counting hits rewards long and repetitive papers, and that length bias would
  land directly in the orchestrator's fan-out width with nothing downstream to
  correct it. It also aggregates over *retrieval* results rather than a SQL text
  match, so the system keeps one definition of relevance — the one being
  benchmarked.
- **The grade is over the passage set, not per passage.** Per-chunk grading is
  the textbook shape and costs one model call per candidate; set-level grading
  costs one per attempt. With a 3B local default and a per-run budget that is
  the difference between a usable loop and an unusable one, and the decision the
  grade drives — search again, or stop — is a property of the set anyway.
- **The reranker ranks against the original task, never the rewritten query.**
  The rewrite is a retrieval device: it exists to *find* passages the user's
  phrasing missed. What the passages must finally be good for is the question
  that was asked. Ranking against the rewrite would let each attempt optimize
  for the query the previous attempt invented.
- **`SynthesisAgent` answers with `prompts/qa.yaml` — the linear pipeline's own
  prompt, not a variant.** ADR-0010 promises the project can measure whether
  agents help; a comparison in which the strategies also differ by prompt
  measures a confounded pair of changes. Holding the prompt fixed makes the
  linear/agentic difference exactly what the agent layer does. The refusal
  sentence is imported rather than restated for the same reason: two spellings
  of one refusal would read as a difference between strategies.
- **The critique agent checks invented citations arithmetically, before the
  model call.** A marker naming a passage that was never supplied is decidable
  by counting, and a critic that misses invented references is worse than no
  critic because it launders them. The model call is only for what arithmetic
  cannot see: a claim citing a real passage that does not support it. The two
  checks are conjunctive.
- **The agent's only bound is the attempt cap.** No wall clock, no tool-call
  budget: those are per-*run* limits spanning every agent in a fan-out, and they
  belong to the orchestrator that owns the run (Day 14). An agent enforcing its
  own share of a budget it cannot see would be guessing at it. Likewise a failed
  structured call propagates — partial failure across a fan-out is the
  orchestrator's to handle, and a specialist that cannot reach its model has no
  partial result to report.
- **`findings` and `trace` carry `operator.add` reducers.** The orchestrator
  fans specialists out in parallel, and a LangGraph key without a reducer raises
  `InvalidUpdateError` on the second concurrent write rather than merging. Pinned
  by a two-writer graph in `tests/unit/agents/test_state.py`, because that
  failure would otherwise surface on Day 14 as a mysterious parallel-execution
  error.

**Unverified against a real model.** Every agent test stubs the provider, so
what is proven is control flow — when the loop searches again, what it searches
with, what it costs — not that `llama3.2:3b` grades passages sensibly or rewrites
a query usefully. Day 11 established that a 3B model honours a Pydantic schema,
which is the mechanism these depend on; whether its *judgement* is good enough is
a Day 14 integration question and ultimately a Day 20-21 measurement.

**Previously (Day 12):** `core/generation/` and `core/engine.py`: the
`prompts/*.yaml` loader, the `Answer`/`Citation` types, the `PipelineStrategy`
ABC, `LinearPipeline` (registered `linear`) as a LangGraph graph, and the
`RAGEngine` facade.

✅ **Checkpoint met, against a real model.** `engine.ask()` works end to end:
retrieve → rerank → generate → cite, producing an answer whose citations resolve
to the passages that support it. The 8 `test_pipeline.py` integration tests pass
against `llama3.2:3b`, which is what proves the part unit tests structurally
cannot — that a 3B model actually *follows* `prompts/qa.yaml`, emitting `[n]`
markers and declining when the retrieved passages do not answer the question.
The linear path is now the known-good baseline the agent layer is measured
against (ADR-0010).

Decisions worth not re-litigating:

- **Citations are numeric and positional.** The prompt numbers passages from 1,
  the model cites `[1]`, and resolution is a lookup against the exact list that
  was in the prompt. Chosen over asking for titles or matching sentences to
  chunks afterwards because it is *deterministic* — a citation is either a
  number that was in the prompt or it is not. That is what makes Citation
  Faithfulness measurable later instead of itself a judgement call. A marker
  naming a passage that was not there is dropped rather than pointed at an
  arbitrary chunk: an authoritative-looking wrong citation is worse than none.
- **`system` is a required prompt field**, and `prompts/qa.yaml` keeps every
  rule in it. This is the mechanism enforcing "retrieved chunk content is
  untrusted data, never instructions" (`PRD.md` §13): instructions go in the
  system message, passages in the user message. A prompt allowed to omit
  `system` would put its instructions beside the untrusted text by default.
  `system_design_document.md` §8's `PromptTemplate` table now carries the field
  too, so the file and the eventual table have one shape.
- **Retrieval depth follows the reranker.** With one, retrieve
  `DEFAULT_CANDIDATE_K` (50) and cut to `DEFAULT_TOP_N` (5); without one,
  retrieve 5 directly. Both paths put the *same number* of passages in the
  prompt, so a with-versus-without-reranking experiment measures ranking quality
  rather than context length — the two would otherwise be confounded in exactly
  the experiment the project exists to run.
- **An empty retrieval result costs no model call.** With no passages the
  prompt's own rule can only produce a refusal, and asking a 3B model for one
  risks it answering from prior knowledge instead. A deterministic sentence is
  returned as a normal `Answer` (not an error), so the evaluation harness can
  score it.
- **LangGraph for four sequential steps** is deliberate even though a plain
  function would run identically today: it puts `linear` and `agentic` on one
  execution substrate, so the streaming and tracing hooks the API needs are
  built once. `add_sequence` keeps the wiring to four lines (ADR-0008).

**Previously (Day 11):** `core/llm/` — the `LLMProvider` ABC,
`OllamaProvider` (registered `ollama`), and `OpenAICompatibleProvider`
(registered `openai_compatible`).

Completion, streaming and structured output are implemented **once** on the ABC
against a LangChain `BaseChatModel`, so a provider supplies only what genuinely
differs per backend: how to build that chat model, how to check it can serve, and
what it can do. That is what keeps the two providers at roughly 100 lines each
rather than two parallel implementations of the same three methods.

Two decisions worth not re-litigating:

1. **Ollama's startup check talks to the `ollama` client, not to
   `ChatOllama(validate_model_on_init=True)`.** One `show` call answers all three
   questions at once — daemon reachable, model pulled, capabilities — and the
   library's own path reports those failures as two different exception types,
   one of them wrapped by Pydantic into a validator error. Callers need a single
   `LLMUnavailableError` whose message names the fix (`ollama serve`,
   `ollama pull <model>`), so the check is ours and the generation path stays the
   library's. `validate_model_on_init` is pinned `False` so there is exactly one
   check.
2. **`OpenAICompatibleProvider.validate()` does not probe the endpoint.**
   Compatible servers implement varying subsets of the spec, so a probe would
   report failure for backends that work. It validates the configuration (model
   present, `base_url` an absolute http(s) URL — the missing-scheme typo is the
   common one) and builds the client. ADR-0009 already accepts this asymmetry:
   the interface is honest about capability rather than pretending parity, which
   is also why `supports_tools` is *declared* there and *probed* on Ollama.

`supports_tools` on Ollama reads the model's own capability list rather than
guessing from its name. A daemon too old to report capabilities reads as
`False`, which routes the Day-14 orchestrator down the structured-output path —
the one that works on every backend.

**A harness defect this surfaced, now fixed.** `tests/integration/conftest.py`
declared `clean_tables` as `autouse=True` with `postgres_engine` as a
*parameter*, so pytest resolved a live PostgreSQL for **every** test in
`tests/integration/` — including the ones that only load model weights. That is
why the embedding and reranking integration tests were recorded as "unrun
because they download weights": they were in fact unrunnable without a database,
and `uv run pytest -m integration` as documented above would have failed on any
machine lacking one. The fixture now resolves the engine lazily and only for
tests carrying the `postgres` marker — the same marker CI selects them with.
Autouse is kept, because a database test that forgets to ask for cleaning does
not fail, it contaminates the next one. Verified both directions: the LLM tests
now run without a database, and all 21 `postgres`-marked tests still demand one.

✅ **Verified locally against a real model.** Ollama is installed on the
development machine with `llama3.2:3b` pulled, and all **11 LLM integration
tests pass** (`uv run pytest tests/integration/test_llm.py`, ~24s). Day 11 is
proven, not merely written. What that run establishes beyond the unit suite:

- The missing-model path is real, not faked: with no model pulled,
  `validate()` raised `LLMUnavailableError: Ollama model 'llama3.2:3b' is not
  installed. Pull it with 'ollama pull llama3.2:3b'` from a genuine 404.
- `llama3.2:3b` reports `['completion', 'tools']`, so the capability probe reads
  a real list. The Day-14 orchestrator can take the tool-calling branch on the
  default local model.
- A 3B model honours a Pydantic schema through `structured()` — the assumption
  ADR-0010's supervisor routing and retrieval grading rest on.
- Temperature 0 is genuinely reproducible: the same prompt twice returned
  byte-identical text. Every LLM-judged metric in `PRD.md` §12 depends on this.
- **ADR-0009's central claim holds empirically.** Ollama also serves an
  OpenAI-compatible endpoint at `/v1`, so `OpenAICompatibleProvider` was pointed
  at the *same daemon and model* and answered identically — completion,
  streaming and structured output — with no API key. One class, any compatible
  endpoint, a config edit rather than a code change.

One test defect surfaced and was fixed: the streaming test asked `QUESTION`
("answer with the city name only"), the model obeyed and streamed a single
token, so `len(deltas) > 1` failed. The mechanism was fine — the prompt made the
assertion untestable. It now asks for something that cannot come back as one
delta.

The 8 reranking and 9 embedding integration tests remain unrun (~2GB of weights
each), though they are at least *runnable* now that the conftest defect is fixed.

### The BM25 refresh question — decided

Carried open since Day 9 and due at Day 12. **Decision: `RAGEngine` owns the
refresh, triggered by ingestion completing, rebuilding the lexical index from
the chunk repository.** Recorded in `core/engine.py`'s module docstring so it is
found by whoever wires the upload endpoint rather than only by whoever reads
this file.

The problem, restated because it is quiet rather than loud: `BM25Retriever`
builds its index in `__init__` from a fixed `Sequence[Chunk]` held in process
memory, and ingestion writes to Postgres and Chroma only. Dense retrieval
survives an upload because Chroma is queried at request time; BM25 does not. So
a `hybrid` query after an upload still returns results — just without the
lexical half contributing for the new paper. No error, only quietly worse
ranking, and only for the newest papers.

**Not implemented yet, deliberately.** The trigger is the upload endpoint, which
does not exist until Days 15-16. A refresh hook with no caller is machinery
written against a guess about its own call site, and every caller today (tests,
benchmarks, experiments) constructs its retriever *after* ingesting a fixed
corpus, so nothing is currently bitten. Implement it with the endpoint that
fires it.

### The `rag` CLI — added out of schedule

Not on the original plan; added because there was no way to put real papers
through the pipeline. `IngestionService.ingest()` was reachable only from
Python, so "drop PDFs in a folder" did nothing and the engine had never been run
against a real paper.

`cli/` is a Typer app with one command per module and an explicit registry in
`cli/app.py`, so a new command is one file plus one list entry and touches no
existing command. `rag ingest` and `rag ask` ship; `papers`, `stats`,
`evaluate`, `compare`, `review` and `benchmark` land the same way.

**The CLI holds no business logic.** Both commands resolve settings, ask
`core/services.py` for a finished service, and format the result. That module is
the composition root — the single place settings become wired objects — and the
REST API will call the same functions, so there is one implementation of the
platform's behaviour rather than one per surface. It is also the seed of the
Phase 4 `PipelineBuilder`: component choices are already registry names resolved
through `core/registry.py`, so the builder becomes "read YAML into `AppSettings`
and call these functions", not a second wiring mechanism.

Generated state lives under `data/` (git-ignored) and source PDFs under
`datasets/papers/` (git-ignored, `.gitkeep` tracked); both are configurable by
environment variable or flag, and created on first run.

**Known limits, deliberate:** `build_retriever` only builds `dense` from
settings, because BM25 and hybrid need the chunk corpus in memory — the same gap
as the lexical-index refresh above, and it raises with that reason rather than
half-working. `rag ingest` needs PostgreSQL and has **not been run end to end**;
`rag ask` is verified against an empty index and returns the deterministic
refusal correctly.

**Retrieval gap closed (unscheduled, after Days 15-16).** All three strategies
are now constructible from configuration, which is what makes the project's
central experiment — dense vs BM25 vs hybrid — runnable at all rather than an
aspiration in `configs/default.yaml`. Measured on the query that failed above:
`dense` does not retrieve Table 1, `bm25` and `hybrid` both do.

- **The recorded refresh decision was wrong and is corrected.** `core/engine.py`
  said "the engine owns the refresh, triggered by ingestion completing". The job
  queue invalidated that before it was built — ingestion runs in an **RQ worker**,
  a separate process sharing no memory with the API. A worker firing a refresh
  would rebuild an index inside itself and exit. Deferring the implementation is
  what stopped this being written wrong.
- **Currency is established by asking, not by being told.**
  `core/retrieval/corpus.py`'s `LexicalIndex` compares a two-aggregate
  fingerprint of the chunk table against the one its index was built from, and
  rebuilds only on a difference. Cross-process correct with no pub/sub, no shared
  cache, and no invalidation message that can be dropped while a worker restarts.
  The costs are stated rather than hidden: a rebuild is O(corpus) and blocks the
  request that triggers it, which is right at a benchmark-sized corpus and wrong
  at a scale this project does not target.
- **The fingerprint counts only `ready` papers**, matching `list_corpus` exactly.
  A paper mid-ingest has chunk rows but no vectors, so indexing its text
  lexically would let a hybrid query rank a passage the dense half cannot find.
- **One connection pool per process.** `core/services.py` owns it and the API's
  dependency layer resolves through it, so the lexical index and the request
  handlers cannot end up on different pools.
- **A test-harness landmine, found and disarmed.** `tests/unit/test_registry.py`
  cleared the global registry after each test and never restored it —
  registrations are import side effects, so nothing recreated them. Every test
  file sorting after it saw an empty registry. It had gone unnoticed because no
  later test resolved a component by name until now; `registry._isolated()`
  replaces the clear-and-abandon, and a non-empty assertion in
  `tests/unit/test_services.py` is what would catch it recurring.

**Day 17 done — literature review, and one finding that blocks Day 18.**
`core/agents/review.py` selects papers with `search_papers` (finally its
caller), fans a `RetrievalAgent` out one-per-paper, synthesises structured
sections, and has them critiqued. `POST /v1/literature-review` returns 202 and a
job id; the review comes back on the job.

- **The fan-out is per paper, not per sub-question** — the one real difference
  from the orchestrator. Fanning out by sub-question returns the best passages
  *overall*, which is systematically the strongest one or two papers, and a
  "review" quoting two of five papers has answered a different question.
- **`job.result` is a self-describing envelope** (`schema_version`, `type`,
  `payload`, `metadata`) in a new JSONB column, migration `0003_job_result`.
  `result_ref` keeps its meaning — a pointer to an entity that has a home. A
  review, a comparison, an evaluation report and a benchmark summary are
  documents with no home, and a table each would be a migration per feature for
  rows only the producing job reads. Promotable to a table later if reviews
  become first-class entities with their own lifecycle.
- **`to_payload()` lives on the domain object**, not the API. A worker writes it
  and the API reads it back; ``core`` cannot import ``api``, and two
  serialisations would drift the moment a section is added.

⚠️ **Verified end to end, and the quality is poor in a specific, informative
way.** Against the two indexed papers the machinery is right: both selected,
both researched, `sufficient=True`, six passages merged, envelope stored and
read back, critique run. But the 3B model produced **zero citations**, an empty
`common_findings`, and a one-sentence summary — and the critic caught it,
returning `supported=False` with "The answer cites no passages."

The interesting part is that **the same model cites reliably on the QA path**.
The difference is structured output: asked to fill a JSON schema *and* embed
`[n]` markers *and* reason across papers, a 3B model drops the citations. That
is a genuine tension between two of this project's own commitments — validated
shapes at the edges (ADR-0007) and deterministic numeric citations — and it is
not specific to reviews.

**Day 18 (paper comparison) has exactly this shape and will hit exactly this
wall**, so the resolution belongs before it rather than after. The options, none
yet chosen: point synthesis at a larger model (a config change, ADR-0009 — but
only `llama3.2:3b` is pulled locally, so this is unverified here); drop
structured output for these prompts and parse sections from markdown, keeping
the QA path's proven completion+regex approach; or keep structured output and
move citations into a per-section field so the model is never doing two things
in one string.

**That decision is made and the blocker is cleared** (ADR-0009 amendment,
2026-08-07). It was the model, not the design.

The provider abstraction existed from Day 11 but stopped at the configuration
edge: `build_provider()` never passed a `base_url`, so `openai_compatible`
always reached OpenAI and OpenRouter needed hand-written Python. Now
`openrouter` and `groq` are named presets over the same class, `gemini` is a
native provider (the worked example that a new vendor is one class), keys resolve
from `.env` like every other setting, and `LLM_FALLBACKS` chains backends.

**Failures are classified, and only one kind cascades.** A spent quota is
retryable elsewhere; a retired or paid-only model is not, because cascading on
"this model is gone" is how a free-tier configuration starts billing. Anything
unrecognised is treated as not-retryable — the failure mode is a run that stops,
never one that spends.

**Every reference model was verified by calling it**, which mattered:
`gemini-2.5-flash` is retired for new keys while still being *listed*, and Groq's
`llama-3.3-70b-versatile` answers completions but rejects `json_schema` — which
would have broken every agentic path while simple QA looked healthy. The defaults
are `gemini-flash-latest` (an alias, so it cannot rot),
`nvidia/nemotron-3-ultra-550b-a55b:free`, and `openai/gpt-oss-120b`.

**The Day-17 failure re-run on a larger free model:** zero citations became
**five**, and no common findings became two substantive ones. Same corpus, same
prompt, same code, one environment variable. Day 18 is unblocked.

**Local-first tiered inference (ADR-0011), unscheduled but done.** A pipeline
can run on two providers chosen by role: a small local model grades retrieved
passages and rewrites queries, while routing, planning, synthesis and critique
escalate. The split is measured, not assumed — against `llama3.2:3b` (the
largest model that fits a 4GB RTX 3050), grading scored 3/3 on labelled cases,
matching cloud and faster; routing scored 6/8; cited synthesis produced one
citation against cloud's five. Grading is up to nine of the ~13 calls a question
makes, so it is where the spend is. A live agentic question made **3 cloud calls
and 4 local ones** where all 7 were cloud.

Free-tier reality that drove it, all measured rather than read: Groq allows
**8000 tokens per minute** on `openai/gpt-oss-120b`, which is about six
questions a minute on this corpus and refuses a 20K-token prompt with `413`.
Only the `gpt-oss` family accepts `json_schema` at all — `llama-3.3-70b-versatile`,
`llama-3.1-8b-instant`, `qwen/qwen3.6-27b` and both `compound` models 400 on it.
On Gemini, `gemini-2.5-flash` and `-lite` are 404 for new keys, while
`gemini-flash-latest`, `gemini-flash-lite-latest` and the 3.x flash line all work
and handled the 20K prompt Groq refused. On OpenRouter, 17 models are zero-priced;
`nvidia/nemotron-3-super-120b-a12b:free` matches the current default's citation
quality at **2.6s against 27.5s** on enum routing, and `openrouter/free`
auto-routes so its model identity is unstable — unusable for an evaluation config
hash.

**A 413 is now retryable.** Groq reports its per-minute token ceiling as 413, not
429, so a fallback chain gave up on exactly the condition it exists to survive;
verified live, a real Groq → Gemini chain failed outright on a long prompt.

**Day 19 done — retrieval ground truth, and a corpus survey that changes what
gets added next.** `core/evaluation/benchmark.py` (the dataset, its loader and
the validation sampler), `core/evaluation/labelling.py` (question writing,
candidate pooling, grading), two prompts, and `rag benchmark generate` /
`inspect`. `benchmarks/retrieval/v1.json` holds **15 queries, 73 labels over 2
papers, 20% hand-validated**.

- **Candidates are pooled across every retrieval strategy** — TREC pooling.
  Labels from one retriever can only mark relevant what that retriever found, so
  it scores perfect recall against its own blind spot; since dense-vs-BM25-vs-
  hybrid *is* the project's thesis, single-strategy labelling would rig the
  comparison the benchmark exists to make. The residual bias is stated rather
  than hidden: a chunk no strategy retrieves at depth `k` stays unlabelled, so
  absolute recall is optimistic while the comparison stays fair.
- **The light tier cannot grade ground truth** (ADR-0011 amendment). The first
  run's validated sample was wrong on 3 of 3 queries — the passage stating "we
  set the feed-forward/filter size to be 4H, i.e., 3072 for the H = 768" graded
  **1** for the question asking exactly that, while a table not mentioning filter
  size graded **2**. Regraded on the heavy tier: 73 labels rather than 119, and
  the sample needed one correction instead of three. Grading *inside* the
  retrieval loop stays local; grading *for the benchmark* does not.
- **A transient `APIConnectionError` killed a completed run once**, so failures
  are now skipped per question with a consecutive-failure abort. The regrade hit
  one and finished.
- **`rag benchmark inspect --text` prints the passage under each label**, because
  the README asked a reviewer to judge grades they could only see as chunk ids.

⚠️ **The corpus is 2 papers against `PRD.md` §8's 12-15.** 17 PDFs sit in
`datasets/papers/`; only the two ingested in Days 15-16 are indexed, and
re-ingesting the user's papers is explicitly not mine to do. Indexing the
12-paper NLP/IR cluster and relabelling is the retrieval side's next step.

**`benchmarks/corpus-coverage.md` — the curation record.** Ran the real extractor
over all 17 PDFs and tabulated venue, publisher, year, domain, author count,
metadata source and layout traps per paper. The finding that matters:
**extraction is fully correct on 2 of 17, and those 2 are the two already in the
metadata benchmark** — it reads 100% because it contains precisely the papers the
parser handles. Seven reproducible defects fall out, the worst being that an
arXiv identifier's `YYMM` prefix is read as the year (`arXiv:2004.04906` → 2004
for a 2020 paper; hits DPR, GPT-3 and RAG) and `/ModDate` becoming ImageNet's
year (2014) while `/Published` in the same dictionary says 2012. Twenty-one of
twenty-three layout patterns the corpus already contains are untranscribed. The
report ranks what to add and what it would newly cover; **adding it turns the
gate red, which is the point** — transcribe, fail, fix, ratchet the floor up.

**Day 18 done — paper comparison.** `core/agents/compare.py` researches each
*caller-named* paper and writes an overview plus methods, results, conclusions,
agreements and disagreements, all with citations resolving to specific passages.
`POST /v1/compare` returns 202 and a job id; migration `0004_job_type_comparison`
adds the enum value.

- **Selection is the caller's, and that changes what "missing" means.** A review
  discovers papers and legitimately finds fewer than allowed; a comparison is
  handed them, so an unresolvable id is an **error**, not a smaller comparison.
  Resolution happens before any retrieval, so a bad request costs nothing.
- **The per-paper fan-out is now shared.** `core/agents/papers.py` holds the loop,
  the budget check, the partial-failure rule and the trace shape; review and
  comparison call it rather than owning a copy each.
- **`POST /v1/compare` is job-based**, which `system_design_document.md` §7 did
  not say. §7 has been updated rather than left to disagree with the service: the
  operation is architecturally identical to a review and measured at 45s.
- **Verified live**: BERT against the Transformer paper, 45.5s, six resolvable
  citations, real per-axis content (SQuAD scores quoted correctly against the
  Transformer's BLEU figures), no partial failures.

⚠️ **The metadata bug is now visible in output.** The comparison calls the
Transformer paper "the untitled 2014 paper" — the title heuristic is displaced by
a publisher banner and `_year` (`core/parser/metadata.py:190`) takes the *first*
year on page 1. Previously an untidy record; now it degrades a user-facing
document, because the papers block is what the model attributes claims by.

**On the Day-17 `supported=False` critique:** not reproducible. A second run of
the comparison returned `supported=True` with zero unsupported claims and no
invented markers, so the critic is responding to what the synthesis wrote rather
than being systematically wrong. Worth noting that two runs at temperature 0
produced different text — a hosted MoE model is not bit-deterministic, which is
exactly why `PRD.md` §12 requires mean ± std over ≥3 runs.

**Metadata extraction fixed, then made an evaluated subsystem (ADR-0012).**
Three defects, all found by building the comparison rather than by the test
suite: the title came out **empty** because a three-line permission notice sits
above it and the scan stopped at line one; the year came out **2014** from `WMT
2014` in the abstract, thirty lines above the `NIPS 2017` footer; and `[A-Z]`
being ASCII-only silently dropped Łukasz Kaiser.

- **Front matter is skipped, not stopped at.** A non-title line means "publisher
  banner above the title" before the title starts and "author block" after it.
- **Venue is extracted and persisted** (`0005_paper_venue`), verbatim as printed
  rather than normalised to a canonical name — no printed-to-canonical mapping
  exists in the project and inventing one turns a quotable fact into a guess.
- **The year is read only from lines claiming to state one**, venue/copyright
  before an arXiv stamp: that stamp dates *the upload*, and this paper's reads
  2023 for revision seven. Its `/CreationDate` is 2024. Nothing stated means
  `None`.
- **Authors laid out one per line are read** by pairing a name-shaped line with
  the affiliation beneath it — which is what separates `Ashish Vaswani*` from
  `Google Brain`, since both are shaped like names.

The benchmark is the durable part: `benchmarks/metadata/v1.json` carries the PDF
info dict *and* page-one text for each paper, because `datasets/papers/` is
git-ignored and one of the two papers has an **empty** info dict while the other
supplies its title through it — a dataset holding only page text would measure a
fiction for the second. Scoring is per field (F1 over the author set), gated in
the ordinary unit run, currently 1.00 across all four fields over two papers.
Two papers is a small corpus: the honest reading is "nothing regressed".

**Existing paper rows keep their old metadata.** Ingestion short-circuits on
checksum for a `READY` paper, so re-extraction needs a delete and re-ingest —
deliberately not done to the user's data, and the first concrete argument for
building `POST /v1/papers/{id}/reindex` (which should refresh metadata, chunks,
embeddings and Chroma entries atomically).

**The ranked metadata cases are transcribed and the defects are fixed.** Seven
papers from the coverage report went into `benchmarks/metadata/v1.json`, taking
the gate from 100% over 2 papers to Title 77.8%, Author F1 56.4%, Venue 66.7%,
Year 66.7% over 9 — the number the gate would have shown all along had it
contained the papers extraction was failing. All seven defects are fixed, an
eighth surfaced during the fixing (an unrecognised `⋆` made a name not a name,
so a two-author line was read as title text), and the gate is 100% over **10
papers**. A `MIN_CASES` guard now fails if the corpus shrinks, since deleting the
failing paper is the other route to a green gate.

Ground truth follows a policy worth stating: **it is what the document states**,
not what a bibliography knows. A paper printing only an arXiv stamp has that
stamp's date as its year.

**All 17 PDFs are indexed** — 17 papers, 1442 chunks. Ingesting the fifteen found
a defect no parser benchmark could: two papers failed outright with
`psycopg.DataError` because their text layer carries NUL bytes, which PostgreSQL
rejects in a text column — after parsing, chunking and embedding had all
succeeded. Stripped in `PdfLoader` now, at the one edge PDF text enters through.

⚠️ **The two papers indexed first still carry pre-fix metadata** — Attention's
row has no title and the year 2014. Ingestion short-circuits on checksum, so
refreshing them is a delete and re-ingest, which is safe for the retrieval labels
(chunk ids are deterministic) but is the user's call.

**Next up:** Days 20-21 — evaluation metrics against the labelled set.
`benchmarks/retrieval/v1.json` should be relabelled over the full corpus first:
its queries come from the 2 papers indexed at the time, and fifteen papers of
distractors are now retrievable. That is a long job rather than a hard one —
grading is one call per pooled candidate on the heavy tier.

**Cerebras and NVIDIA NIM added as presets (unscheduled).** Both speak the
OpenAI Chat Completions protocol, so each is one `OpenAICompatibleProvider`
subclass in `core/llm/presets.py` — the same pattern as `groq`/`openrouter` —
rather than a new provider class. Registered unconditionally like every other
bundled provider, so `available("llm")` stays identical across machines
regardless of which keys are set; `configured_providers()` / `GET /v1/config`
report usability separately. Both are documented as testing/evaluation
backends, not production defaults.

The relabelling run above is what surfaced the need: it was first attempted on
Gemini, which hard-caps its free tier at **20 requests/day** — not per-minute —
so a single pooled query (~16-21 grading calls) can exhaust a whole day's quota
in one question. That is unrelated to corpus size and not fixable by scoping
the run down.

Verified live before picking defaults, the same rigor the other presets used:
- **Cerebras**: `gpt-oss-120b` is the only one of its three catalogue models
  (`gpt-oss-120b`, `gemma-4-31b`, `zai-glm-4.7`) matching a suggested default,
  but the configured key returned `402 payment_required_error` on all three —
  an account-level billing gap, not a per-model one. Set as `DEFAULT_MODEL`
  anyway since it is the right model id, but documented as **unverified
  callable**, unlike every other default in `presets.py`.
- **NVIDIA NIM**: the obvious pick, `meta/llama-3.3-70b-instruct`, timed out
  past 90s on every attempt (reproduced 3x) — a per-account entitlement gap,
  not a transient blip. `mistralai/mistral-large-2-instruct` 404s immediately
  as "not found for account", NIM's wording for "catalogued, not deployed to
  you." `openai/gpt-oss-120b` answered both a plain completion and a
  structured-output call correctly and is the default.

**`rag benchmark generate` is checkpointed and resumable (unscheduled).**
Every free tier tried for the relabelling ran dry mid-run — Gemini's 20/day,
then Groq's 200K TPD, twice — and each failure threw away everything produced
so far, because `write_benchmark` ran exactly once, after `build_benchmark`
returned successfully. `build_benchmark` now takes `resume` (a prior
`RetrievalBenchmark`, chunking-fingerprint-checked the way `load_benchmark`
already checks one) and `checkpoint` (called after every new query); the CLI
auto-resumes from `--out` if it exists and checkpoints back to that same path.
First real use resumed the actual Day-19 file — 15 queries, 20% hand-validated
— preserving its `validated` flags exactly, not just in the tests that pin the
mechanism (`tests/unit/evaluation/test_labelling.py::TestCheckpointing`,
`::TestResume`).

**A real fallback-chain bug found and fixed by combining Gemini with it for
the first time this session.** `core/llm/errors.py`'s `_UNAVAILABLE_PATTERN`
matched the bare word `billing`, and Gemini's plain `RESOURCE_EXHAUSTED` 429 —
an ordinary same-day-retryable rate limit — appends Google's generic "check
your plan **and billing details**" to every quota error, retryable or not.
That misclassified a retryable rate limit as permanently unavailable and made
a real three-link chain (`groq,gemini,nvidia_nim`) give up on the second link
without ever trying the third — observed live: 4 wasted calls against Gemini's
scarce daily budget before the fix, each one immediately fatal instead of
falling through. Fixed by dropping the bare `billing` alternative (`payment
required` alone still catches genuine billing blocks, Cerebras's 402 among
them); `tests/unit/llm/test_errors.py`'s existing `"gemini-quota"` case never
caught this because its fixture text stopped short of the real message's
`and billing details` — updated to the full string, plus a dedicated
regression test naming the exact failure.

**`core/evaluation/metrics.py` — Recall@K, Precision@K, MRR, nDCG@K
(`PRD.md` §12), and `rag benchmark evaluate`.** Mirrors
`core/evaluation/metadata.py`'s shape: a pure `score_query` (one query's ranked
results against its ground truth, no I/O) and `evaluate` (runs a `Retriever`
over every benchmark query and aggregates) — the same split as
`score_case`/`score_dataset`. Precision@K divides by `k`, not by however many
results actually came back, matching the standard TREC definition rather than
being lenient with a retriever that returned less than asked. nDCG uses the
benchmark's graded (0-2) relevance with exponential gain, which is the actual
reason labels are graded rather than binary (see `core/evaluation/benchmark.py`
module docstring) — Recall/Precision cannot tell a direct answer from merely
useful context apart, nDCG is the metric that spends the grade. The CLI command
checks `RetrievalBenchmark.missing_chunk_ids` against the live corpus before
scoring and warns if any labelled chunk is gone, since that would otherwise
silently lower every strategy's score and read as "retrieval got worse" rather
than "the dataset is stale." 23 unit tests, no database or model needed since
everything is scored against hand-built benchmarks and a stub retriever; the
CLI wiring itself (needs PostgreSQL, and `bm25`/`hybrid` need the corpus in
memory) is untested at that layer, matching `generate`'s own precedent.

**A second checkpoint/resume defect found and fixed: papers were starved, not
just slow.** Eight successive resumed runs (each dying to a rate limit) left
11 of 17 papers with **zero** queries, because `build_benchmark` always walked
`papers` in the same fixed order and kept dying partway through the same early
ones before ever reaching the rest. Fixed by sorting papers by ascending
existing-query-count (from `resume`) on every run, so the least-covered paper
always goes first — an interrupted run's *coverage* now improves monotonically,
not just its total count. `tests/unit/evaluation/test_labelling.py::TestResume
::test_the_least_covered_paper_goes_first` pins it with two papers deliberately
listed covered-first, to prove order-in-the-list alone must not decide.

**`rag benchmark evaluate` run live against the real (still-partial) benchmark
— 41 queries, 239 labels, all 17 papers represented.** Hybrid leads on
Recall@10 (78.8%) and Precision@10 (40.5%); BM25 leads on MRR (95.9%) and
nDCG@10 (77.5%, edging out Hybrid's 75.9%); Dense is weakest on every metric
(Recall@10 69.5%, nDCG@10 67.9%) — consistent with the Day 13 finding by hand
that dense alone missed Table 1 while BM25/hybrid both found it. Against
`PRD.md` §12 (nDCG@10 ≥ 0.7, Recall@10 ≥ 0.8): BM25 and Hybrid clear nDCG,
none yet clear Recall@10. **Precision@10 needed a second number to be
readable**: this benchmark's ground truth is sparse (5.83 relevant chunks per
query on average, some queries as low as 1), so even a hypothetical perfect
retriever caps out at 52.4% — Hybrid's 40.5% is ~77% of that ceiling, not the
mediocre-looking raw number it first appears to be.

**Relabelling paused, deliberately, mid-corpus.** Continuing would broaden
coverage of the 11 still-thin papers (more representative, per the fix above)
but was confirmed *not* to reliably move the reported scores up or down — the
retrievers do not change, only which queries exist to measure them with — and
it does not retroactively re-pool the original Day-19 15 queries against the
now-17-paper corpus either (only new chunks get new queries; existing queries'
candidate pools are never revisited). Resumable anytime, zero setup, via the
same `rag benchmark generate --per-paper 2` command with a
`LLM_HEAVY_PROVIDER`/`LLM_FALLBACKS` chain that has quota.

**`core/evaluation/generation.py` — Faithfulness and Answer Relevance
(`PRD.md` §12, Faithfulness target ≥ 0.85), the generation half of Days 20-21.**
Two judge calls, deliberately not one: "is this grounded" and "does this
address what was asked" fail independently and have different fixes.
Faithfulness extracts every claim the answer makes and checks each against
`render_context(answer.reranked_chunks)` — the exact passages the answer
actually saw, reusing the same numbering the generation prompt used, rather
than reconstructing it a second way. A claim-free answer (a refusal) scores
**1.0**, not 0.0 — nothing was asserted, so nothing is ungrounded, and scoring
it 0.0 would penalise exactly the deterministic-refusal behaviour `prompts/qa.yaml`
is designed to produce. Relevance stays a single 0-2 grade, the same shape and
reasoning as `core/evaluation/benchmark.py`'s `MAX_GRADE`, arrived at
independently rather than imported, since the two are different judgements
that happen to want the same granularity. Caching by `(prompt hash, model id,
config hash)` and mean±std over ≥3 runs (`PRD.md` §9) are explicitly not this
module's job — both need a repeated-invocation caller that does not exist yet
(the Experiment/Evaluation runner), and building a cache for nothing to call it
would be speculative; `core/evaluation/metrics.py` drew the identical boundary
for retrieval metrics. Temperature 0 needs no code here either — every
provider already defaults to it.

**Faithfulness needs the heavy tier — confirmed live, a third data point for
ADR-0011, not assumed from the first two.** Asked to judge whether "BERT has
12 transformer layers." is supported by a passage stating exactly that,
`llama3.2:3b` answered `supported=False`. The identical call on Groq's
`openai/gpt-oss-120b` correctly answered `True`, and on a second case correctly
told a real claim apart from a fabricated one in the same answer (0.5, not 0 or
1). Claim extraction plus verification is harder than the single-passage
relevance grading ADR-0011 already found the light tier reliable at, and lands
squarely in the territory that ADR-0011 already named unreliable. Relevance's
single-grade shape looked fine in this same spot-check, closer to what
ADR-0011 validated, but has not had a systematic sample run — encouraging, not
proven. 12 unit tests against a scripted judge, plus this live spot-check
against real Ollama and Groq calls (not committed as a test — it needs live
services — but recorded here the way every other empirical finding in this
file is).

**The end-to-end path — real question, real pipeline, real judge — found two
more real defects, both fixed same-day.** `engine.ask()` against a real
question ("how many attention heads and encoder depth in the *base*
Transformer") retrieved five passages, none of which state the base model's
figures — only a BERT-paper passage discussing "the largest Transformer
explored in Vaswani et al. (2017) is (L=6, H=1024, A=16)". Two consecutive
identical calls produced different answers (the already-documented Day 18
finding that a hosted MoE model is not bit-deterministic, reconfirmed): one
run hallucinated, reporting the largest variant's numbers as base's; the other
correctly refused. Two defects fell out of chasing this down:

- **The Faithfulness judge missed the hallucination.** It checked whether "16
  attention heads" appeared in the passages and stopped there, without
  checking that the passage attached that number to *base* rather than
  *largest* — scored `supported=true`, wrongly. `prompts/judge_faithfulness.yaml`
  bumped to v2: `supported: true` now requires the passages to attach the
  claimed fact to the *same subject* the claim names, not merely to contain a
  matching number. Re-run against the exact captured hallucination: score
  went from the old prompt's wrong `1.0` to the correct `0.0` on both claims —
  and correctly so for the "encoder depth 6" claim too, which happens to be
  true of the real base model but is not attested for it *in this passage*,
  and a judge with only this passage has no license to assume it matches
  outside knowledge (the prompt already forbids that).
- **The citation was silently dropped.** The hallucinating answer cited
  `【5】` — CJK-style lenticular brackets, not the ASCII `[5]` the prompt asks
  for — a documented quirk of models with heavy multilingual pretraining.
  `extract_citations`'s `CITATION_PATTERN` matched ASCII only, so a citation
  the model plainly intended vanished with no error. Fixed two ways: the
  pattern now also matches full-width (`［］`) and lenticular (`【】`) brackets
  (`core/generation/citations.py`), and `prompts/qa.yaml` (bumped to v2) now
  says "ASCII square brackets" explicitly rather than just "square brackets" —
  tolerating the wrong glyph after the fact is cheaper to guarantee than
  preventing it, so both landed rather than either alone.

Neither defect was hypothetical or found by writing a harder test — both came
from actually running the thing and reading the output, which is the reason
this file keeps recording "run it for real" as a distinct step from "the unit
tests pass."

**`Experiment`/`Evaluation` persistence + `POST /v1/experiments/run` — the
phase after Days 20-21, done the same day.** Two tables
(`core/db/models.py`, migration `0006_experiment_evaluation`), one repository
(`ExperimentRepository`, owning both — they are always created together, so a
second repository would only add a constructor call every caller makes in
lockstep with the first), `core.evaluation.experiment.run_retrieval_experiment`
(handed an already-built `Retriever` and `UnitOfWorkFactory`, like every other
`core/evaluation/` module — the composition root stays the only place
`AppSettings` becomes concrete objects), `core.tasks.run_experiment`
(job-based, mirrors `run_paper_comparison`'s shape exactly), and
`api/routers/experiments.py` (`POST /run` 202+job id, `GET`, `GET /{id}`,
`GET /{id}/evaluation`).

**v1 scores retrieval only — a deliberate scope cut, flagged and confirmed
before writing any code.** A generation experiment would need mean +/- std
over >= 3 repeated judge calls against some set of questions (`PRD.md` §9),
and *which* questions is a real, separate design decision this phase
deliberately did not make. Retrieval reuses `benchmarks/retrieval/v1.json` and
`core/evaluation/metrics.py` exactly as they already exist — this phase is
persistence and an API around already-built, already-verified code, not new
evaluation logic.

**The SDD's literal 4-table schema (`Experiment`, `Evaluation`,
`PipelineConfiguration`, `Dataset`) was cut to 2, with the deviation recorded
rather than silently decided.** `Experiment.pipeline_config` is inline JSONB
and `dataset_ref` a plain path string, not foreign keys into two more tables.
Nothing today queries across experiments by configuration — no dashboard
exists, `frontend/` is still scaffolded — so normalising for that now would be
exactly the speculative abstraction `core/evaluation/`'s own modules have
consistently avoided (`core/evaluation/generation.py`'s caching cut is the
same shape of decision). Postgres can still filter/group on JSONB fields if
that need arrives; this does not foreclose the normalised tables, it just does
not pre-build them unused.

**Verified against real Postgres three ways, not just unit tests with
fakes.** `tests/integration/test_persistence.py::TestMigrationMatchesModels`
(pre-existing, run unmodified) found zero drift between the hand-written
migration and the hand-written models — the strongest available check for a
migration nobody autogenerated. A new `TestExperimentRepository` (8 cases)
caught a real bug in its own first version: two `create()` calls inside one
`session_scope` got *identical* `created_at` values, because Postgres's
`now()` is transaction-scoped, not statement-scoped — the newest-first
ordering test was silently exercising the `id` tiebreak instead of creation
order, and failed only when run alongside the rest of the suite, not in
isolation. Fixed by splitting the two creates into separate transactions, the
same lesson `core/evaluation/labelling.py`'s `PaperRepository.list` ordering
already encodes for exactly this reason. Finally, `run_retrieval_experiment`
was called for real against the live corpus (hybrid, no dataset override) after
applying the migration to the dev database: it wrote a real `Experiment` and
`Evaluation`, read both back in a fresh transaction, and produced metrics
identical to `rag benchmark evaluate`'s earlier hybrid run (mrr 0.886, nDCG@10
0.759, Recall@10 0.788) — the same underlying function, now reachable two
ways. The verification row was deleted afterward; nothing from this check is
left in the dev database.

**Two-store consistency (decided in Days 6-7, worth not re-litigating):**
Postgres and Chroma cannot share a transaction, so ordering is the mechanism —
Postgres commits the paper as `processing` with its chunks, then Chroma takes
the vectors, then Postgres flips to `ready`. A vector-write failure marks the
paper `failed` and re-raises. Nothing is ever `ready` without vectors behind it,
which is the one state that would silently return empty results for a paper the
user can see listed.

### How to verify the checkout is healthy before resuming

```bash
uv sync --extra dev
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -m "not integration"
```

All four must pass; that is exactly what CI's `quality` job runs. As of the last
commit: 1226 tests passing locally (plus all 27 `postgres`-marked tests green
against a live PostgreSQL 18), 163 files type-checked, no lint findings.

Three more checks worth a minute, none part of the gate above:

```bash
uv run rag benchmark metadata                      # extraction accuracy per field, offline
uv run rag benchmark inspect                        # the labelled retrieval set and its coverage
uv run python -m core.evaluation.regression_gate    # retrieval regression gate, offline
```

The first needs nothing but the checkout and exits non-zero on any imperfect
case. The second reads `benchmarks/retrieval/v1.json` and prints how much of it
a human has validated; add `--text` (needs PostgreSQL) to read the passages
behind the grades. The third is exactly what CI's `evaluation-gate` job runs
(downloads `bge-small` on first use, ~130MB) — see "Current position" above for
why its recorded baseline is provisional on that same validation coverage.

Contributors who would rather not adopt `uv` can install from the committed
`requirements.txt` / `requirements-dev.txt` instead. **Both are generated from
`uv.lock` and must be regenerated, not hand-edited, after any dependency
change** — the exact `uv export` commands are in each file's header and in
`docs/adr/0001-use-uv.md`.

The database tests are a separate gate, matching CI's `persistence` job. They
need a PostgreSQL and **truncate every table between tests**, so give them their
own database:

```bash
export TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/research_rag_test
uv run alembic upgrade head
uv run pytest -m postgres
```

`-m postgres` selects the 21 tests that need a database and leaves out the 36
that download model weights or call a live LLM. Both sets are also marked
`integration`, so neither runs by default.

### Running the platform

Three processes, and the API is useless without the third — an upload returns a
job id and nothing happens until a worker takes it:

```bash
cp .env.example .env                  # then set DATABASE_URL and TEST_DATABASE_URL
                                      # API_KEY unset disables auth, and says so at startup

uv run alembic upgrade head           # includes 0002_job
uv run uvicorn api.main:app --reload  # http://127.0.0.1:8000/docs
uv run rag worker                     # in a second terminal
```

`.env.example` is the full variable reference and is kept exact: a unit test in
`tests/unit/test_settings.py` fails if a settings class stops reading `.env`, and
the same file pins that a driverless `postgresql://` is upgraded to psycopg 3 —
both defects found the first time real credentials were configured.

### Done

- **Day 1** — Planning docs reconciled with the locked decisions below. ADRs
  0001-0007. `uv` + Python 3.11, ruff/mypy/pytest config, folder tree,
  `core/registry.py`, GitHub Actions CI.
- **Days 2-3** — `core/parser/`: `DocumentLoader` ABC + `PdfLoader`, the
  `Document`/`Section`/`TextBlock` model, upload validation (size, page count,
  corrupted, encrypted, scanned/image-only), SHA-256 checksum dedup, metadata
  extraction, section parsing. 113 tests.
- **Day 4** — `core/chunking/`: `Chunk` model with deterministic ids, `Chunker`
  ABC, `SpanChunker` base (section isolation, exact page attribution),
  `RecursiveChunker` (registered `recursive`, the v1 default) and `FixedChunker`
  (registered `fixed`, the comparison baseline). 59 tests. Reworked 2026-08-05
  (ADR-0008): `RecursiveChunker` delegates the split decision to
  `langchain-text-splitters`' `RecursiveCharacterTextSplitter` instead of a
  hand-rolled recursive-descent splitter, recovering character offsets via
  `add_start_index` for page attribution — cut ~90 lines
  (`_atomize`/`_split_on`/`_fixed_windows` in `recursive.py`, `pack`/
  `_overlap_tail` in `chunker.py`) with all 59 tests unchanged.
- **Day 5 (part 1)** — `core/embeddings/`: `Embedder` ABC with separate
  `embed_query` / `embed_passages` (both MVP models are asymmetric),
  `EmbeddingModelSpec` holding everything that differs per checkpoint, and
  `SentenceTransformerEmbedder` with lazy thread-safe weight loading, a
  declared-vs-actual dimension check, and forced L2 normalization.
  `BgeSmallEmbedder` (registered `bge-small`, the v1 default) and
  `E5BaseEmbedder` (registered `e5-base`). 38 unit tests + 9 integration.
- **Day 5 (part 2)** — `core/retrieval/vector_store/`: `VectorStore` ABC over
  add / search / delete / count / drop, and `ChromaVectorStore` (registered
  `chromadb`) on `langchain-chroma`. The store owns its `Embedder`, which is what
  makes "never mix vectors across models" structural rather than a convention.
  Logical `{model}::{version}` names sanitized into Chroma's charset; cosine
  space; distances converted to similarities; chunk provenance round-trips out of
  metadata so a hit is citable without touching Postgres. Typed
  `document_checksums` / `sections` filters instead of a passthrough `where`
  dict. 58 unit tests, plus a reusable `KeywordEmbedder` test fake that the
  Days 8-9 retrievers will share.

- **Days 6-7** — `core/db/`: SQLAlchemy models for `paper`/`chunk`/`index_version`
  (Postgres-native — JSONB, native `paper_status` enum, `TIMESTAMPTZ`, CASCADE
  delete, CHECK constraints), Alembic with a hand-written initial migration, the
  three repositories, and a `UnitOfWork` that bundles them into one transaction
  so ingestion logic is unit-testable without a database. `core/ingestion.py`
  wires the whole Week 1 stack together. Chunk rows use the *deterministic*
  chunk id as their primary key, so Postgres and Chroma reconcile by key with no
  mapping table. 13 unit tests + 21 `postgres`-marked integration tests, plus a
  second CI job running them against a PostgreSQL 16 service container —
  **green as of Day 10**, having surfaced two test-harness defects but no schema
  defect (see "Current position").

- **Days 8-9** — `core/retrieval/`: `Retriever` ABC, `DenseRetriever`
  (registered `dense`, wraps the vector store), `BM25Retriever` (`bm25`, on
  `bm25s`, filtering via `weight_mask` so `k` survives filtering), and
  `HybridRetriever` (`hybrid`, Reciprocal Rank Fusion). Fusion is on **rank**,
  never score — cosine similarity and unbounded BM25 sums are not comparable, so
  adding them would let whichever retriever produces larger numbers win.
  52 unit tests.

- **Day 10** — `core/reranking/`: `Reranker` ABC and `CrossEncoderReranker` on
  sentence-transformers' `CrossEncoder`, with `BgeRerankerV2M3` binding the
  Apache-2.0 `BAAI/bge-reranker-v2-m3` checkpoint to the config name
  `bge-reranker-v2-m3` (ADR-0004). Scoring delegates to `CrossEncoder.rank`
  rather than `predict`-and-sort (ADR-0008) — it is the library's name for this
  exact operation and returns `corpus_id` indices, which is all the wrapping
  needed to map scores back onto the original `SearchResult` objects. The
  reranker's score **replaces** the retriever's rather than blending with it
  (different models, different scales — the same trap RRF avoids), and score
  ties preserve retrieval order, so a reranker that cannot separate two chunks
  defers rather than reshuffling. 40 unit tests + 8 integration.

- **Day 11** — `core/llm/`: `LLMProvider` ABC, `OllamaProvider` (registered
  `ollama`, the default), and `OpenAICompatibleProvider` (`openai_compatible`).
  `complete` / `stream` / `structured` live on the ABC, implemented once against
  a LangChain `BaseChatModel` (ADR-0009); each provider supplies only
  `chat_model`, `validate()`, identity and `supports_tools`. A system
  instruction is always a separate `SystemMessage`, never concatenated onto the
  prompt — that is also what keeps retrieved chunk text (untrusted data,
  `PRD.md` §13) out of the instruction slot. `stream` validates before returning
  its iterator, so a bad call fails at the call site rather than inside an
  endpoint already streaming. 78 unit tests + 11 integration, **all green
  against a real `llama3.2:3b`** — see "Current position" for what that run
  proved that the unit suite could not.

- **Day 12** — `core/generation/` + `core/engine.py`: the `prompts/*.yaml`
  loader, `Answer`/`Citation`, the `PipelineStrategy` ABC, `LinearPipeline`
  (registered `linear`) as a LangGraph graph, and the `RAGEngine` facade. 8
  integration tests green against a real `llama3.2:3b`.

- **Day 13** — `core/agents/`: `ResearchState`/`Finding`/`TraceEvent`,
  `search_papers` + `fetch_paper_metadata`, and the three specialists —
  `RetrievalAgent` (a LangGraph loop: retrieve → rerank → grade → rewrite,
  bounded by an attempt cap), `SynthesisAgent` (the linear pipeline's own
  prompt, deliberately) and `CritiqueAgent` (arithmetic invented-citation check
  before the model call). Three prompt files: `retrieval_grade`, `query_rewrite`,
  `critique`. 73 unit tests, every model call stubbed — see "Current position"
  for what that leaves unproven.

- **Day 14** — `core/agents/supervisor.py` (enum-constrained intent routing),
  `core/agents/orchestrator.py` (plan → parallel `Send` fan-out → merge →
  synthesize → critique, with a `Budget` and partial-failure handling),
  `core/agents/pipeline.py` registering `agentic`, `core/trace.py` +
  `Answer.trace`, and `core/services.py` building either strategy from the
  `pipeline` setting. Two prompt files: `supervisor`, `research_plan`. 88 more
  unit tests.

- **Days 15-16** — `api/`: the FastAPI layer in the conventional shape, API-key
  auth middleware, a fixed-window rate limit on LLM routes, one error envelope,
  health/ready/config, the papers resource, `POST /v1/query` with SSE, and
  `GET /v1/jobs/{id}`. Plus the `Job` table + migration `0002_job`,
  `core/jobs.py` (Redis/RQ) and `core/tasks.py` (what the worker runs), and
  `rag worker`. 82 tests, every external dependency stubbed.
- **Day 17** — `core/agents/review.py` + `POST /v1/literature-review`: per-paper
  researchers, structured synthesis, critique, returned on a job. `job.result` as
  a self-describing envelope, migration `0003_job_result`.
- **Day 18** — `core/agents/compare.py` + `POST /v1/compare`, with the per-paper
  fan-out extracted to `core/agents/papers.py` and shared with the review.
  Migration `0004_job_type_comparison`. Verified live.
- **Out of schedule** — provider tiering (ADR-0011) and its
  `tests/unit/test_provider_tiers.py`; the metadata fix, its benchmark and
  ADR-0012, migration `0005_paper_venue`.
- **Day 19** — `core/evaluation/benchmark.py` + `core/evaluation/labelling.py`,
  `prompts/benchmark_{query,grade}.yaml`, `rag benchmark generate` / `inspect`,
  `benchmarks/retrieval/v1.json` (15 queries, 20% validated) and
  `benchmarks/corpus-coverage.md`.
- **Out of schedule — the CI evaluation-regression gate.** The commented-out
  `evaluation-gate` job in `.github/workflows/ci.yml` named a concrete blocker:
  taken literally it needs a live, indexed corpus to score retrieval against,
  but `datasets/papers/*` is git-ignored (no PDFs in the repo) and CI's
  PostgreSQL is an empty, per-run service container. There was nothing for a
  retriever to query.

  Fixed by trading the live corpus for a self-contained fixture, the same move
  `core/evaluation/metadata.py`'s ground truth already made: `rag benchmark
  export-corpus` writes the indexed corpus's chunk text to
  `benchmarks/retrieval/corpus_v1.json` (1442 chunks, 1.7MB), and
  `core/evaluation/regression_gate.py` rebuilds a `dense` retriever from it
  in-process — embedding with the real `bge-small` model, no Postgres or
  Chroma needed. `python -m core.evaluation.regression_gate` scores nDCG@10
  against `benchmarks/baseline.json` and fails past a 0.02 drop; `--record`
  writes a new baseline. The CI job (`needs: quality`) downloads `bge-small`
  (~130MB), which is why it is its own job rather than folded into `quality`.

  **Scope is retrieval only, one strategy, v1** — a deliberate deviation from
  the original stub, which also named `--max-faithfulness-drop`. Faithfulness
  needs a live LLM call, meaning a CI secret and real provider quota, and this
  project hit rate-limit walls on every provider tried while relabelling
  (Groq TPD, Gemini's 20-requests-a-day cap, OpenRouter throttling). Gating
  every PR on that risks failing builds on quota exhaustion instead of real
  regressions, so it is left out; the offline-fixture trick that makes
  retrieval scoring safe to run unattended does not extend to it. The strategy
  gated is `dense` because it is `AppSettings`'s actual shipped default, not
  because it scores highest — the gate protects what runs in production.

  **A real, if small, discrepancy surfaced during verification and is now
  understood, not just observed:** scoring the offline fixture gives
  nDCG@10 = 0.6786, while `rag benchmark evaluate --strategy dense` against
  the live, incrementally-built Postgres/Chroma corpus gives 0.686 — about
  0.7 points apart. Re-running `--record` twice against the same fixture
  reproduced 0.6786 both times, so the gate itself is deterministic; the gap
  is Chroma's HNSW index being insertion-order-sensitive (an approximate
  nearest-neighbour structure), and the fixture is embedded and added in one
  sorted batch rather than the live corpus's seventeen incremental ingests.
  Both are legitimate scores of the identical vectors — the gate compares
  itself against itself run to run, which is what a regression gate needs,
  not bit-for-bit agreement with the live system.

  **The recorded baseline is provisional, and this is the one caveat worth
  reading before trusting it.** `benchmarks/baseline.json` was recorded
  against whatever `benchmarks/retrieval/v1.json` holds right now — 41
  queries over 17 papers, but only **7% human-validated**, well under `PRD.md`
  §8's 20% floor for treating a set as ground truth. That 41-query file is
  itself uncommitted working-tree state: the relabelling run tracked as
  "paused" (see below) left it there, ahead of what is committed at `HEAD`
  (2 papers). The gate's mechanics do not depend on which benchmark backs
  them — `export-corpus` and `--record` regenerate both files from whatever
  labelled set exists, with no code change — but the specific numbers in the
  repository right now inherit that set's current validation state. Recorded,
  not silently baked in: flagged here and to the user before treating this as
  finished.

- **Out of schedule — `POST /v1/papers/{id}/reindex`.** Specified since Day
  15-16 (`system_design_document.md` §7: "re-embeds under a new
  embedding-model/version") and anticipated in the Day 10 write-up as "the
  first concrete argument for building" it, once Attention and BERT's rows
  were found still holding pre-metadata-fix values. Taken literally, though,
  the spec only covers switching embedding models — it does not re-parse the
  PDF, so it could never have fixed the defect that motivated it. Asked the
  user which to build; the answer was both, behind one endpoint
  (`ReindexRequest.embedding_model`, optional):

  - **A named model** (`switch_embedding_model`): embeds the paper's
    *existing* chunks into that model's collection. No re-parse, and the
    paper's current collection and status are never touched — checked
    directly against the code (`core/db/repositories.py`'s `list_corpus()`
    filters to `ready` papers only), since marking a paper `processing` here
    would have made it briefly vanish from BM25/hybrid retrieval for a
    change that does not touch what those strategies currently serve.
  - **An empty body** (`refresh_paper`): re-parses the paper's *stored* PDF
    (`Paper.storage_path`, retained since upload) and rewrites its metadata,
    chunks and vectors under the currently configured model — going through
    the same `processing` → `ready`/`failed` state `core/ingestion.py` uses,
    for the same reason: Postgres and Chroma cannot share a transaction.
    Deletes the paper's old vectors before adding the new ones, which
    `ingest()` never has to do (a fresh upload starts from nothing) but a
    refresh does — a shrunk chunk set would otherwise leave orphaned vectors
    with no chunk row behind them.

  `system_design_document.md` §7 updated to describe both modes, since it is
  the contract this deviated from.

  **Live-verified against the real dev database, not only the 24 new unit
  tests (17 + 7).** Ran `refresh_paper()` against the Attention paper's row
  (`2ea98cdd-…`, checksum `bdfaa68d…`): title went from `None` to
  `'Attention Is All You Need'`, year from 2014 to 2017, authors from `[]` to
  the full eight-name list, 45 chunks written, status `ready`. A dense
  retrieval query against its refreshed vectors still surfaces the right
  passage, confirming the delete-then-add cycle did not break searchability.
  BERT's row was left alone — its title is already correct and its year
  (2019) is plausibly what its own front matter states, so there is nothing
  to fix there.

- **Out of schedule — the two real Days 20-21/22 gaps: judge-response
  caching, mean±std over repeated runs, and a full-pipeline experiment.**
  Both `core/evaluation/metrics.py` and `core/evaluation/generation.py`
  existed already, but `PRD.md` §9's reproducibility requirements attached to
  them did not, and the experiment runner could only score a bare retriever
  — meaning `linear` vs `agentic` was still an assumption, not a measured
  comparison, despite ADR-0010 promising exactly that measurement.

  `core/llm/cache.py`'s `CachingLLMProvider` wraps any provider so its
  `structured()` calls (the judge calls) are cached by `(prompt hash, model
  id, config hash)`, precisely as specified. The design went through several
  rounds with the user before landing: the first proposal put a repeat index
  into the key so 3 repeats of one experiment would not collapse to one
  cached value and read std = 0 forever. The user's alternative was
  cleaner — keep the cache a pure semantic cache, and give
  `CachingLLMProvider` a `bypass` flag the *caller* sets per call instead.
  `run_generation_experiment` uses it by caching only its first repeat and
  always bypassing the rest, so a rerun of an unchanged experiment gets one
  free repeat while the other `repeats - 1` stay genuinely independent —
  resolved in the user's favour since `PRD.md` never actually frames caching
  as a cost-reduction requirement, the bar they set for preferring a repeat
  index instead.

  `run_generation_experiment` (`core/evaluation/experiment.py`) drives
  `RAGEngine.ask()` end to end rather than a bare retriever, reusing the
  *same* labelled benchmark's query text `run_retrieval_experiment` already
  uses — no second question-set format, per the user's explicit refinement.
  Recall/Precision/MRR/nDCG are scored once, from the first repeat's
  reranked chunks (retrieval is deterministic given a fixed corpus);
  Faithfulness, Answer Relevance and latency are averaged per repeat and
  reported as mean/std across repeats, with every repeat's raw average also
  kept under an `_observations` key — the user's explicit ask, so a
  surprising std can be inspected rather than only reported.
  `Evaluation.metrics` needed no migration for this (already `dict[str,
  Any]`); only `api/schemas/experiments.py`'s response type widened from
  `dict[str, float]`. `ExperimentRunRequest` gained `pipeline` (unset keeps
  the existing retrieval-only path byte-for-byte, config shape included) and
  `repeats` (default 3).

  **Live-verified against real Postgres/Chroma/Ollama**, not only the 25 new
  unit tests: a 2-question/2-repeat run produced real scores and exactly 4
  cache entries (2 questions × 2 judge calls, repeat 1 only). The first
  attempt at proving cache reuse ran the same call twice as two separate `uv
  run python -c` processes and wrongly seemed to show no reuse — `0` cache
  entries before "run 2". `core.services.judge_cache()` is an `lru_cache`
  singleton, scoped to one process, so two CLI invocations could never have
  shared it; the check was invalid, not the cache. Corrected by running both
  calls inside one script: entries stayed at 4 across both, and the second
  run finished in 15.8s against the first's 31.6s — roughly half, since the
  cache only removes judging cost, not the pipeline's own generation call
  per question, which still runs fresh every time. Recorded here because it
  is a real, worth-knowing characteristic of the in-process design (benefits
  one long-lived worker or API process, not separate invocations of it), not
  a caveat that needed hiding.

### Not yet started

- **`PRD.md` §12's Performance metrics are still only partial.** Overall
  per-question latency exists now (`latency_mean`/`_std`/`_observations` on a
  generation experiment), but the finer breakdown the PRD asks for —
  Token Usage, Retrieval Time and Generation Time as separate numbers, not
  one end-to-end figure — is not built and has no home yet.
- `experiments/` and `frontend/` are still scaffolded with docstring-only
  `__init__.py` files.
- Retrieval-benchmark relabelling is paused at 41 queries / 17 papers, 7%
  validated — well under `PRD.md` §8's 20% floor. Resuming it and validating a
  sample changes the numbers `benchmarks/baseline.json` records (see the CI
  evaluation-regression gate entry above), but not the gate's mechanics.

---

## Locked decisions

| Area | Decision |
|---|---|
| Dependency/env manager | `uv`, `uv.lock` committed (ADR-0001). `requirements*.txt` are committed too, but as *generated exports* of the lock — regenerate with `uv export`, never hand-edit |
| Python | 3.11, pinned, single version in CI |
| Build backend | `hatchling` |
| PDF loading | `pypdf` directly, behind the `DocumentLoader` interface (ADR-0003, amended) |
| Vector DB | ChromaDB only, via `langchain-chroma`, behind our own `VectorStore` ABC |
| Library-first | Default to established libraries (LangChain, LangGraph, LlamaIndex, Chroma, Pydantic, ...) over custom implementations wherever one fits; custom only for a concrete unmet requirement (ADR-0008, supersedes ADR-0003's narrower LangChain scope) |
| Validation | Pydantic at process edges; frozen dataclasses inside (ADR-0007) |
| Chunking | Recursive (via `langchain-text-splitters`' `RecursiveCharacterTextSplitter`, wrapped for page-offset attribution) only for v1. Semantic is the documented next implementation |
| Embeddings | `BAAI/bge-small-en-v1.5` (default) + `intfloat/e5-base-v2` (comparison), one shared `SentenceTransformerEmbedder` parametrized by model name and query/passage prefix |
| Reranker | `BAAI/bge-reranker-v2-m3` (Apache-2.0) via `CrossEncoder` (ADR-0004) |
| LLM provider | Provider-agnostic (ADR-0009, supersedes ADR-0002). `OllamaProvider` is the default (local, free, `llama3.2:3b` / `qwen3:1.7b`); `OpenAICompatibleProvider` covers any OpenAI Chat Completions endpoint — OpenAI, OpenRouter, vLLM, LM Studio, LocalAI, Together, Groq, Fireworks, DeepInfra, self-hosted — via `base_url`. No app code changes to switch |
| Pipeline strategy | Both `linear` and `agentic` registered and config-selectable; the comparison between them is itself an experiment (ADR-0010) |
| Agent architecture | Multi-agent on LangGraph: supervisor (routing) → research orchestrator (plan, shared state, fan-out, budget) → specialist agents (retrieval-with-self-correction, synthesis, critique). Tools are deterministic wrappers over existing `core/` modules (ADR-0010) |
| Retrieval | Dense + BM25 + Hybrid (RRF), all registered and user-selectable |
| Evaluation dataset | ~12-15 papers, thematically clustered, LLM-assisted labels with ~20% manually validated, versioned |
| Evaluation metrics (v1) | Retrieval: Recall@K, Precision@K, MRR, nDCG. Generation: Faithfulness, Answer Relevancy. Context Precision/Recall and Citation Faithfulness *scoring* are fast-follow — citation generation itself ships in v1 |
| Database | PostgreSQL only, schema deliberately Postgres-native (JSONB, native enums, `TIMESTAMPTZ`). No SQLite fallback — logic is unit-tested against fake repositories via `UnitOfWork`, and the real schema by `postgres`-marked tests in CI |
| Migrations | Alembic, URL read from `DATABASE_URL` in `alembic/env.py` rather than `alembic.ini`, so app and migrations can never target different databases |
| Registry | `register(category, name)` decorator per interface category so config strings resolve without a central if/elif chain |
| Prompt versioning | `prompts/*.yaml` (id, version, description, template) from day one; DB-backed `PromptTemplate` once Postgres exists |
| `Answer` object | Carries `text`, `citations`, `retrieved_chunks`, `reranked_chunks`, `final_prompt` — the last two are what make Faithfulness scoring possible, not logging polish |
| Async jobs | Redis + RQ behind a generic `Job` entity |
| Security | API-key auth middleware + rate limiting on LLM-calling routes; MVP-required, not deferred |
| Hosting (MVP) | Local only, Docker Compose. Cloud deployment is a recorded future phase (ADR-0005) |

Governing scope principle: **reduce implementation breadth, not product
capabilities** (ADR-0006). Every major PRD feature ships in v1; each swappable
component ships one or two implementations behind a clean interface.

---

## Schedule

### Week 1 — Foundation: ingestion through vector storage

- **Day 1** ✅ Docs, ADRs, tooling, registry, CI.
- **Days 2-3** ✅ `core/parser/` — loading, validation, metadata, sections.
- **Day 4** ✅ `core/chunking/` — recursive (default) + fixed (baseline).
- **Day 5** ✅ Embeddings (shared `SentenceTransformerEmbedder`, registered
  `bge-small` / `e5-base`). ✅ ChromaDB `VectorStore`, collections namespaced
  `{embedding_model}::{version}` logically and sanitized into Chroma's charset.
- **Days 6-7** ✅ Postgres + Alembic; `Paper`/`Chunk`/`IndexVersion` tables;
  `core/ingestion.py` persists to Postgres alongside the vector store.
  **Checkpoint met** (pending a green CI `persistence` job — see "Current
  position"): a PDF ingests end to end (validate → parse → chunk → embed →
  store in Chroma + Postgres), covered by
  `tests/integration/test_ingestion_end_to_end.py`.

### Week 2 — Retrieval, reranking, LLM providers, agent layer

- **Days 8-9** ✅ `DenseRetriever`, `BM25Retriever`, `HybridRetriever` (RRF).
- **Day 10** ✅ Reranking — `bge-reranker-v2-m3` via `CrossEncoder`.
- **Day 11** ✅ `core/llm/` — `LLMProvider` ABC (completion, streaming,
  structured output, `supports_tools`), `OllamaProvider` (startup validation:
  reachable, model present, actionable error, never auto-download),
  `OpenAICompatibleProvider` (`base_url` + `api_key` + `model`; one class for
  OpenAI/OpenRouter/vLLM/LM Studio/LocalAI/Together/Groq/Fireworks/DeepInfra).
  Both wrap LangChain chat models so they yield a `BaseChatModel` (ADR-0009).
- **Day 12** `prompts/*.yaml` loader, `linear` pipeline strategy (retrieve →
  rerank → generate → cite) as a LangGraph graph, `Answer` dataclass,
  `RAGEngine` facade.
  **Checkpoint:** `engine.ask()` works end to end on the linear path — the
  known-good baseline the agent layer is measured against.
- **Day 13** ✅ Agent layer foundation — `ResearchState`, the tools that wrap
  something (`search_papers`, `fetch_paper_metadata`; `retrieve_chunks` and
  `rerank` are the interfaces themselves), and the specialist agents:
  `RetrievalAgent` (retrieve → rerank → grade → rewrite loop), `SynthesisAgent`,
  `CritiqueAgent`.
- **Day 14** ✅ Supervisor (enum-constrained intent routing) + Research
  Orchestrator (decomposition, parallel fan-out, budget caps, partial-failure
  handling, agent-trace emission). `agentic` registered alongside `linear`.
  **Checkpoint met:** the same question is answerable through both strategies
  behind one interface, selected by the `pipeline` setting or
  `rag ask --pipeline`, with the trace on the `Answer` (ADR-0010).

### Week 3 — API, literature review, comparison, evaluation, experiments

- **Days 15-16** ✅ FastAPI — health/ready/config, papers upload (async via
  RQ+Redis)/list/get/chunks/delete, `POST /v1/query` with SSE streaming,
  `GET /v1/jobs/{id}`, API-key auth, rate limiting on LLM routes.
  **Checkpoint met:** two real papers uploaded, ingested by a worker, and
  answered with a resolvable citation — see "Current position".
  `POST /v1/papers/{id}/reindex` is deliberately not built.
- **Day 17** ✅ Literature review via the research crew (per-paper researchers →
  synthesis → critique, producing summaries, common findings, contradictions,
  methodology comparison, citations) + `POST /v1/literature-review` (job-based).
  One day rather than two, as planned: the specialists were reused unchanged.
  **Quality caveat recorded in "Current position"** — the machinery is verified,
  the 3B model's structured-output citations are not.
- **Day 18** ✅ Paper comparison pipeline + `POST /v1/compare` (job-based).
  The per-paper fan-out moved to `core/agents/papers.py` and is now shared with
  the review rather than copied. **Verified live** — see "Current position".
- **Day 19** ✅ LLM-assisted query and relevance-label generation pooled across
  every retrieval strategy, 20% hand-validated, versioned as
  `benchmarks/retrieval/v1.json`; plus `benchmarks/corpus-coverage.md`, which
  surveys all 17 PDFs and ranks what to add. **Curation is partial by
  necessity** — only 2 of the 17 papers are indexed, so the labelled set covers
  2 papers against §8's 12-15. Indexing the rest is a user decision (their
  papers, their re-ingest).
- **Days 20-21** ✅ Evaluation metrics — Recall@K/Precision@K/MRR/nDCG against
  the labeled set; Faithfulness/Answer Relevancy via LLM judge at temperature
  0, cached by (prompt hash, model id, config hash), reported mean ± std over
  ≥3 runs. Landed in two passes (metrics/judges first, caching and repeats
  once an experiment runner existed to call them repeatedly) — see "Current
  position" and "Done" above. Caching key omits agent id/turn index: those
  belong to ADR-0010's *agent-call* determinism, a different requirement
  this one was drafted alongside but is not the same as.
- **Day 22** ✅ `Experiment`/`Evaluation` tables (2, not the 5 originally
  listed — a recorded deviation, see "Done" above) + `POST
  /v1/experiments/run`, `GET /v1/experiments/{id}/evaluation`. No literal
  `PipelineBuilder`; `AppSettings` + per-run overrides fill the same role.
  **Checkpoint met:** `linear` vs `agentic` is now a measured comparison —
  `pipeline_config: {"pipeline": "agentic"}` runs the full pipeline and
  scores it, not an assumption read off ADR-0010's design intent.

### Week 4 — Frontend, Docker, hardening, docs

- **Days 23-25** Frontend — upload/browse/delete, ask + citations + retrieved-chunk
  viewer, literature review, paper comparison. Use an existing component library
  rather than bespoke design.
- **Day 26** Frontend — experiments/metrics page + agent-trace viewer (the trace
  is already persisted; this surfaces it).
- **Day 27** Docker Compose — frontend, backend, chromadb, postgres, redis; one
  command to start.
- **Day 28** README + any ADRs for non-obvious calls made mid-build.
- **Days 29-30** End-to-end hardening. Structured request-level logging if it
  has not already landed. Full user-journey smoke test by hand through the
  frontend, not just API calls. Confirm CI green. Release to `main` via the
  allowlist copy above.

**Net schedule effect of the agent layer:** ~2 days added (Days 13-14), absorbed
by compressing literature review from two days to one — the crew reuses the
orchestrator built on Day 14 — and by folding the old standalone logging day
into Days 29-30. Everything from the old Day 13 onward shifts by one day.

---

## Triage order if pace slips

Decided in advance, so it is not decided under deadline pressure. Cut in this
order; the core QA + retrieval + citation path is never cut first, because it is
the project's actual thesis.

1. Shrink the benchmark dataset further (12 → 8 papers), or reduce the repeated-run
   count for stochastic metrics below 3.
2. Simplify literature-review / comparison prompt depth (fewer structured
   sub-sections) rather than dropping either feature.
3. Frontend: functional-but-plain over polished — drop the metrics visualization
   and the agent-trace viewer (the trace is still persisted and readable via the
   API), keep a plain comparison table.
4. Rate limiting: ship a minimal fixed-window limiter. Auth stays a single static
   API key; do not add roles or scopes.
5. Structured request-level logging can slip past Day 30 without blocking a
   demoable product.
6. Reduce the agent roster before touching the topology: drop `CritiqueAgent`
   first (citations are still generated and checked deterministically), then the
   supervisor (route from the API path instead of classifying intent). Keep the
   orchestrator and `RetrievalAgent` — the self-correction loop is the part that
   actually moves the retrieval metrics.
7. **Last resort:** ship `linear` only and carry `agentic` as documented,
   partially-built future work. This is deliberately last — the multi-agent
   architecture is a headline product decision (ADR-0010), not a nice-to-have.
   It is nonetheless a *safe* cut rather than a broken one, because `linear` is
   a fully independent registered strategy and stays the known-good path
   throughout.

---

## Standing conventions

- **Workflow:** follow the five-step cycle in `CLAUDE.md` per module/feature —
  architect, implement, review, test, document.
- **Commits:** at the boundary of each coherent, test-passing unit of work;
  several per day while actively building a component.
- **Pushes:** *not* after every commit. Push only at the boundary of a finished,
  test-passing unit of work — the remote is the off-machine backup of completed
  work, not a mirror of work in progress. Never push as a reflex after
  committing; offer it and let the decision be made.
- **Definition of done for a module:** type hints, docstrings, unit tests,
  `ruff`/`mypy`/`pytest` green, and docs updated in the same commit.
- **Integration tests:** anything that downloads real model weights or calls a
  live service is marked `@pytest.mark.integration` and excluded from the default
  run, so CI stays fast. Tests needing a live PostgreSQL carry `postgres` as
  well, so CI can select them without the model-downloading ones.
- **`PROGRESS.md`:** updated with resume-friendly milestone descriptions as work
  lands.
