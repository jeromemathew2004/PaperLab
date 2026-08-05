# Progress Log

Running log of what's been built, kept in resume-friendly language. Updated as milestones land.

## 2026-08-05 — Day 1: Planning reconciliation + repo scaffold

- Audited and rewrote three architecture/product-requirements documents (PRD, system design, implementation plan) to close a gap where the docs excluded themselves from version control, and to reconcile ~10 scope decisions (LLM provider, reranker model/license, embedding models, chunking strategy, evaluation dataset size/metrics, database schema) made during planning.
- Authored 6 Architecture Decision Records capturing the reasoning behind key engineering trade-offs (dependency tooling, LLM provider selection under a zero-cost constraint, third-party framework scope, open-source license compliance for ML model selection, deployment model).
- Set up Python tooling from scratch: `uv` for dependency management, `ruff` for linting, `mypy` for type checking, `pytest` for testing, all wired into a GitHub Actions CI pipeline.
- Scaffolded a modular package structure (8 independently-swappable subsystems: document parsing, chunking, embeddings, retrieval, reranking, generation, evaluation, plus API/frontend/Docker layers) designed around clean interface boundaries so new model/provider implementations can be added without touching existing code.
- Built a registry/plugin layer that resolves configuration strings to implementation classes, allowing the retrieval pipeline to be reconfigured from a YAML file with no code changes and no central dispatch logic to maintain.

## 2026-08-05 — Day 2: PDF ingestion pipeline

- Implemented the document ingestion module end to end: PDF loading, upload validation, metadata extraction, and structural parsing, behind a single `DocumentLoader` interface that isolates the rest of the system from the PDF backend.
- Designed the parsed-document model so every text chunk retains exact provenance (source section *and* page number) even when a section spans a page break — the prerequisite for the citation feature, which must point a reader to a specific location in a specific paper rather than to the document as a whole.
- Hardened ingestion against the failure modes real uploads exhibit: corrupted files, password-protected PDFs, scanned/image-only papers with no text layer, oversized files, and page-count abuse. Size limits are enforced before the file is read into memory, and a single malformed page degrades gracefully instead of discarding an otherwise-valid paper.
- Added SHA-256 content checksums so re-uploading the same paper under a different filename is detected as a duplicate.
- Wrote heuristic extraction for title, authors, abstract, keywords, publication year, and DOI, combining the PDF metadata dictionary with text-layout analysis and rejecting the tool-generated junk titles ("Microsoft Word - draft_v3.doc") that PDF metadata frequently contains.
- Covered the module with 113 unit tests, including a synthetic-PDF fixture generator that keeps test corpora readable in source rather than committed as opaque binaries.
- Evaluated a third-party dependency being sunset upstream and replaced it with the underlying library it wrapped, removing an unmaintained package from the ingestion path at a cost of ~15 lines — a swap made cheap by the interface boundary established in the design phase.

## 2026-08-05 — Day 4: Chunking

- Built the chunking stage that turns a parsed paper into the units the retriever actually searches over, with two interchangeable strategies (recursive, the tuned default; fixed-width, kept as the naive baseline the evaluation harness measures against) behind one interface.
- Preserved exact provenance through the split: each chunk records the section and the page its first character was printed on, resolved from a per-section offset map rather than approximated — a section spanning a page break yields chunks correctly attributed to both pages. This is what lets a later citation say "Methodology, p. 4" instead of naming the paper alone.
- Made chunk ids deterministic (derived from the document checksum plus position), so re-ingesting an unchanged paper upserts over its existing vectors instead of silently duplicating the corpus.
- Handled the text-fidelity details that make downstream faithfulness scoring meaningful: chunk text is a verbatim slice of the source, separators stay attached to the sentence they end, chunk edges are trimmed of whitespace, and a runt trailing fragment is folded into its predecessor rather than indexed as its own low-value chunk.
- Excluded bibliographies from the index by default (they match queries on surface keywords while answering none of them) and kept the exclusion configurable for the future citation-graph feature.
- Designed the interface so a new strategy — semantic chunking is next post-v1 — implements one method: page mapping, id assignment, overlap, and section isolation are inherited, not reimplemented.
- 59 unit tests covering sizing, overlap, separator preference, page attribution across page breaks, id stability, and constructor validation.

## 2026-08-05 — Day 5 (part 1): Embedding models

- Built the embedding stage that converts chunks into the dense vectors retrieval searches over, supporting both project models (`bge-small-en-v1.5` as the tuned default, `e5-base-v2` as the comparison) through a single implementation parametrized by a model spec — adding a third model is a six-line data change, not new code.
- Modelled the query/passage asymmetry explicitly in the interface rather than leaving it to callers. Both models were trained with different instruction prefixes for the text being searched *for* versus the text being searched *over*; applying the wrong one produces perfectly valid vectors that simply retrieve worse, with no error to debug. Separate `embed_query` / `embed_passages` methods make the mistake unrepresentable, and an integration test measures that the trained prefix actually widens the relevant-vs-irrelevant margin.
- Made model loading lazy and thread-safe: constructing an embedder costs nothing, so the API process, the background worker, and the test suite can all instantiate one they may never call. Weights load once behind a lock, since two concurrent first requests would otherwise each pull a full copy into memory.
- Guarded the vector-width contract at load time — the declared dimension is checked against the real checkpoint — so a wrong spec fails immediately with an actionable message instead of surfacing later as an opaque insert failure against a vector-store collection sized from the wrong number.
- Forced L2 normalization with no opt-out, so cosine similarity reduces to a dot product and every distance the vector store reports sits on one scale; a collection holding a mix of normalized and unnormalized vectors would rank incoherently and raise nothing.
- 38 unit tests that never touch the network (weight loading is replaced at a single seam), asserting the things a returned vector cannot show: which prefix reached which side, that the model loads exactly once and only when needed, and that empty input is rejected before anything is loaded. A further 9 integration tests exercise the real checkpoints and are excluded from CI.
