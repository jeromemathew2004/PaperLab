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
Keeping `info` matters and is not a formality: seven of these papers have an
empty or absent information dictionary and are read entirely from text, two
supply their title and authors through it, and one supplies a title that is a
filename and an author that is a login name. A dataset recording only page text
would measure a fiction for three of the ten.

## Running it

```
uv run rag benchmark metadata      # the report
uv run rag benchmark metadata -v   # plus expected-vs-extracted for failures
```

Exits non-zero when any case is imperfect, so it works as a check and not only
as a display. Needs no database, model or network.

```
Metadata Evaluation

Title Accuracy........100%

Author Precision......100%
Author Recall.........100%
Author F1.............100%

Venue Accuracy........100%

Year Accuracy.........100%

Corpus Size...........10 papers
```

The corpus size is part of the report on purpose, and it is why the gate is worth
anything: the same 100% over the *first* two papers meant only "nothing
regressed", and adding seven papers that were failing dropped it to 56% author F1
before the fixes landed.

## Scoring

Per field, never averaged into one number — the fields fail independently and a
single figure would let a venue regression hide behind a title fix.

- **title, venue** — exact match after folding case, accents, punctuation and
  spacing. PDFs contain ligatures and inconsistent hyphenation; scoring those as
  mismatches would measure the typesetting.
- **authors** — precision, recall and F1 over the name set, reported separately.
  Missing one author of eight and inventing eight are not the same error, and the
  fixes are unrelated: low recall is a layout the scanner does not recognise, low
  precision is a rule loose enough to admit an affiliation. Set-based scoring
  avoids penalising the column order a two-column author block is read in.
- **year** — exact.

Absent-and-not-expected counts as correct: a paper that states no venue is
extracted correctly by finding none.

## Which paper to add next

Not whichever one is to hand. [`../corpus-coverage.md`](../corpus-coverage.md)
surveys every PDF in `datasets/papers/` against the layouts and metadata patterns
already covered, and ranks the additions by what each one newly exercises. It
also records what each remaining paper is blocked on: the five that are not in
here fail on a damaged text layer rather than on extraction logic, so a record
for one would turn the gate red permanently and gate nothing.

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
5. Run `uv run pytest tests/unit/evaluation/`. Raise the floors in
   `tests/unit/evaluation/test_metadata_benchmark.py` if accuracy improved, and
   raise `MIN_CASES` — it exists so the corpus cannot shrink back, since deleting
   the paper that fails is the other way to make a gate green.

## Versioning

The filename carries the version. Changing ground truth invalidates every score
recorded against the old dataset, so a correction to `expected` means a new file
rather than an edit — a benchmark you cannot compare across time is not a
benchmark. Adding a record is not a version bump; changing an answer is.

Floors in the test are the accuracy **measured when they were written**, not
aspirations. They ratchet up as extraction improves; lowering one is a decision
that belongs in a commit message rather than in a quietly passing test run.
