# Metadata extraction benchmark

Ground truth for bibliographic extraction — title, authors, venue, publication
year — taken from real papers and scored by
[`core/evaluation/metadata.py`](../../core/evaluation/metadata.py).

## Why this exists

Extraction is heuristics over text whose layout no standard governs. Two defects
survived the full unit suite for days and only surfaced when a paper comparison
called the 2017 Transformer paper *"the untitled 2014 paper"*:

- its title came out empty, because a three-line publisher permission notice sits
  above it and the scan stopped at the first line;
- its year came out as **2014**, read from `WMT 2014` — a dataset name in the
  abstract, thirty lines above the `NIPS 2017` in the paper's own footer.

Neither was caught because the unit fixtures were invented, and nobody invents a
publisher's permission notice. Ground truth from real papers is the only defence.

## Why the dataset carries text rather than PDFs

`datasets/papers/` is git-ignored and licence-restricted, so a benchmark that
opened the PDFs would not run in CI or on a fresh checkout. Each record instead
carries exactly what `extract_metadata()` consumes:

| field | what it is |
|---|---|
| `info` | the PDF information dictionary, as `pypdf` produced it |
| `page_text` | page one's extracted text, verbatim |
| `expected` | what a careful reader says the answers are |
| `notes` | which traps this paper exercises |

That makes the benchmark offline, deterministic, and honest about the real input.
Keeping `info` matters: one paper here has an **empty** information dictionary
and is extracted entirely from text, while the other supplies its title through
it. A dataset recording only page text would measure a fiction for the second.

## Scoring

Per field, never averaged into one number — the fields fail independently and a
single figure would let a venue regression hide behind a title fix.

- **title, venue** — exact match after folding case, accents, punctuation and
  spacing. PDFs contain ligatures and inconsistent hyphenation; scoring those as
  mismatches would measure the typesetting.
- **authors** — F1 over the name set. Missing one author of eight and inventing
  eight are not the same error, and set-based scoring avoids penalising the
  column order a two-column author block is read in.
- **year** — exact.

Absent-and-not-expected counts as correct: a paper that states no venue is
extracted correctly by finding none.

## Adding a paper

1. Put the PDF in `datasets/papers/`.
2. Emit its inputs:

   ```python
   from pypdf import PdfReader
   reader = PdfReader("datasets/papers/<file>.pdf")
   info = {str(k): str(v) for k, v in (reader.metadata or {}).items()}
   page_text = reader.pages[0].extract_text()
   ```

3. Append a record to `v1.json` with a stable `id`, the `info` and `page_text`
   above, and an `expected` block you filled in **by reading the paper**, not by
   running the extractor — ground truth copied from current output measures
   nothing.
4. Add a `notes` line naming what the paper is hard about.
5. Run `uv run pytest tests/unit/evaluation/` and raise the floors in
   `tests/unit/evaluation/test_metadata_benchmark.py` if accuracy improved.

## Versioning

The filename carries the version. Changing ground truth invalidates every score
recorded against the old dataset, so a correction to `expected` means a new file
rather than an edit — a benchmark you cannot compare across time is not a
benchmark. Adding a record is not a version bump; changing an answer is.

Floors in the test are the accuracy **measured when they were written**, not
aspirations. They ratchet up as extraction improves; lowering one is a decision
that belongs in a commit message rather than in a quietly passing test run.
