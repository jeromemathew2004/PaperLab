# Retrieval benchmark

Labelled query → relevant-chunk judgements, the ground truth Recall@K,
Precision@K, MRR and nDCG are computed against (`PRD.md` §8).

Without this set those metrics cannot be computed at all, and code that scores
retrieval without ground truth is worse than absent — it produces numbers.

## How the labels are made

`rag benchmark generate` does three things per query:

1. **Write a question** from a passage. The passage must contain a specific
   checkable fact, or the passage is skipped.
2. **Pool candidates** — every retrieval strategy, at depth `--candidate-k`.
3. **Grade each candidate** 0–2 against the question.

Both calls go to the **heavy** provider. Grading looks like the cheap constrained
judgement ADR-0011 put on the local tier, and it is not: run that way, the
hand-validated sample was wrong on three of three queries. Inside the retrieval
loop a wrong grade costs one rewrite; here it *is* the ground truth every future
score is measured against.

Grades are 0 (not relevant), 1 (genuinely useful context), 2 (directly answers).
Three levels rather than five, because nobody applies a 5-point relevance scale
consistently and a scale you cannot apply adds noise while looking like
precision. Only grades above 0 are stored.

## The pooling bias, stated rather than hidden

Candidates come from **the union of every retrieval strategy**, and this is the
central methodological choice.

Labels gathered from one retriever can only mark relevant what that retriever
already found. A chunk dense retrieval never surfaces stays unlabelled, and dense
retrieval then scores perfect recall against its own blind spot. Since
dense-vs-BM25-vs-hybrid **is** this project's thesis (`PRD.md` §5a), labelling
from a single strategy would rig the exact comparison the benchmark exists to
make.

Pooling every strategy at depth `k` is the standard mitigation — this is TREC
pooling. Its residual bias is real and worth stating: **a chunk that no strategy
retrieves at depth `k` is never graded**, so absolute recall is optimistic while
the comparison *between* strategies stays fair. Deepen `--candidate-k` to shrink
it; you cannot remove it without exhaustively labelling every chunk against every
query.

## Validation

Generated labels are **candidate** ground truth. Every query is written
`validated: false`, and `PRD.md` §8 requires a human to check ~20% before the set
is trusted.

```
rag benchmark inspect --sample          # the queries to check
rag benchmark inspect --sample --text   # with each graded passage, from Postgres
```

A grade cannot be judged from a chunk id, so `--text` is the form validation
actually uses; the plain form is for seeing the shape of the set.

The sample is deterministic (every n-th by sorted id), so a second reviewer
checks the same queries as the first rather than a fresh random draw.

For each sampled query, read the question and its graded chunks and ask:

- Does the question stand alone? It must not say "the passage", "this paper" or
  "Table 2" — it is asked against a whole corpus.
- Could it be answered by copying words back from one chunk? Then it measures
  string overlap rather than retrieval.
- Is every grade-2 chunk really an answer, and every grade-1 really useful?
- Is anything obviously relevant *missing*? That is the pooling bias showing.

Set `validated: true` on the ones you have checked, and correct or delete the
rest.

## Chunk ids and staleness

Ids derive from `(document_checksum, index)`, so **deleting a paper and
re-ingesting the same file yields the same ids** and the labels survive. What
does not survive is a change to the chunking configuration: different sizes mean
different indices, and the same id then points at different text.

The dataset therefore records the chunker it was built against, and the loader
refuses a file that does not. `RetrievalBenchmark.missing_chunk_ids()` reports
labels pointing at chunks the corpus no longer has — worth running before
scoring, because a stale label lowers recall for every strategy at once, which
reads as "retrieval got worse" rather than "the dataset is out of date".

## Corpus size

`PRD.md` §8 targets ~12–15 thematically-clustered papers for v1, so cross-paper
comparison and synthesis are exercisable too. Check the `papers` block in the
dataset for what it currently covers; a set built over fewer papers measures
retrieval *within* a paper more than *across* a corpus, and its absolute numbers
should be read with that in mind.

`datasets/papers/` holds 17 PDFs and **all 17 are now indexed** (1442 chunks).
This set was labelled when two of them were, so every query comes from those two
while fifteen papers' worth of distractors are now retrievable. The labels stay
valid — a label is a `(query, chunk)` judgement and chunk ids are stable — but
**relabelling over the full corpus is the next step**, and it is a long job:
grading is one call per pooled candidate on the heavy tier, so 17 papers is on
the order of 1500 calls and wants batching against a free tier's daily quota.

## Versioning

The filename carries the version. Changing ground truth invalidates every score
recorded against the old set, so a correction to a label is a new version rather
than an edit. Adding queries is not a version bump; changing an answer is.
