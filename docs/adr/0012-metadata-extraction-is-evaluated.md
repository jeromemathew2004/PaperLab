# ADR 0012: Metadata extraction is an evaluated subsystem

**Status:** Accepted
**Date:** 2026-08-07

## Decision

Bibliographic extraction is treated as a component with measured accuracy rather
than as parsing utility code. It gets:

- a **versioned ground-truth dataset** built from real papers
  (`benchmarks/metadata/v1.json`),
- a **scorer** reporting per-field accuracy (`core/evaluation/metadata.py`),
- a **regression gate** in the ordinary unit run, so CI fails on a drop
  (`tests/unit/evaluation/test_metadata_benchmark.py`).

`venue` is extracted and persisted alongside title, authors and year, so all four
scored fields are things the product actually keeps.

## Context

Two extraction defects survived a full unit suite for days and surfaced only when
a paper comparison called the 2017 Transformer paper *"the untitled 2014 paper"*:

- the title came out **empty**, because a three-line publisher permission notice
  sits above it and the scan treated the first line as the end of the title;
- the year came out as **2014**, read from `WMT 2014` — a dataset name in the
  abstract, thirty lines above the `NIPS 2017` in the paper's own footer.

A third was found while fixing those: `[A-Z]` is ASCII-only, so Łukasz Kaiser was
silently dropped from the author list.

None of this was caught by 900-odd passing tests, and the reason is structural
rather than careless. The fixtures were **invented**, and nobody invents a
publisher's permission notice, a proceedings header followed by a bare page
number, or an author whose name begins with Ł. Extraction is heuristics over a
layout no standard governs, so the inputs that break it are exactly the ones an
author of test data would never think of.

Unit tests answer "does this rule still fire?". They cannot answer "is extraction
getting better or worse?", and that second question is the one that matters for a
component built from accumulating heuristics.

## Consequences

**Ground truth comes from real papers, and the dataset carries inputs rather than
PDFs.** `datasets/papers/` is git-ignored and licence-restricted, so a benchmark
opening the PDFs would not run in CI or on a fresh checkout. Each record instead
carries exactly what `extract_metadata()` consumes — the PDF information
dictionary and page one's text as `pypdf` produced them — making the benchmark
offline and deterministic.

Keeping the information dictionary is load-bearing, not incidental. Of the two
papers in the dataset, one has an **empty** info dict and is extracted entirely
from text, while the other supplies its title and authors through it. A dataset
recording only page text would measure a fiction for the second and would have
masked exactly the path that failed for the first.

**Scores are per field and never averaged.** Title, authors, venue and year fail
independently and for unrelated reasons; one accuracy number would let a venue
regression hide behind a title fix. Authors are scored by F1 over the name set,
because missing one author of eight and inventing eight are different errors, and
set-based comparison avoids penalising the order a two-column author block is
read in.

**Floors are measured, not aspirational.** They record what accuracy was when
they were written and ratchet upward; lowering one is a decision that belongs in
a commit message rather than in a quietly passing test run. All four fields are
at 1.00 over two papers today — a small corpus, and the honest reading is
"nothing regressed", not "extraction is solved".

**This is the first real content in `core/evaluation/`.** It deliberately
precedes the retrieval and generation harness (Days 19-21) and sets the pattern
those follow: a versioned dataset, a scorer that reports rather than judges, and
a gate wired into the normal test run.

### Rejected: scoring against a canonical venue vocabulary

Normalising `Proceedings of NAACL-HLT 2019` to `NAACL 2019` needs a mapping from
printed venue lines to canonical names, which this project does not have and
would have to invent. Venue is therefore stored **verbatim as printed** and
scored against a transcription of the same, which keeps a quotable fact quotable.
A canonical vocabulary can be layered on later without changing what is stored.

### Rejected: generating ground truth by running the extractor

Tempting, and worthless: a benchmark whose answers come from current output
measures only that the code has not changed. Ground truth is filled in by reading
the paper, which is why the dataset README says so explicitly.

## Related

- `core/parser/metadata.py` — the extractor under measurement.
- Existing rows keep their old values: ingestion short-circuits on checksum for a
  `READY` paper, so re-extraction needs `POST /v1/papers/{id}/reindex`, which is
  specified and unbuilt. Nothing backfills them in a migration — re-extraction
  requires re-reading the PDF, which is not a migration's job.
