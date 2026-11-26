# ADR 0008: Library-first — prefer established libraries over custom implementations

**Status:** Accepted
**Date:** 2026-08-05

## Decision

Default to well-known, actively maintained libraries — LangChain, LangGraph,
LlamaIndex, ChromaDB, Pydantic, `pypdf`, `sentence-transformers`, and similar —
for any capability they already provide, instead of writing custom logic for
it. Reach for a custom implementation only when a library cannot satisfy a
concrete project requirement (a specific data contract, a license constraint,
an output shape the pipeline depends on), and even then prefer wrapping or
post-processing the library's output over reimplementing its algorithm.

Shorter code that leans on a library the user already knows is strictly
preferred to longer bespoke code doing the same job — brevity earned by using
a popular library is a plus, not a compromise, even when the bespoke version
was already correct and tested.

## Amends

**ADR-0003 (LangChain scope)** is superseded on this point. That ADR scoped
LangChain narrowly to the Chroma vector-store adapter and explicitly
considered and rejected "adopt LangChain broadly across chunking / retrieval /
generation" as an alternative. That rejection is reversed: LangChain (and
LangGraph, and split-out packages such as `langchain-text-splitters`) may be
used anywhere they fit, not only at the vector-store boundary. ADR-0003's
PDF-loading amendment (`pypdf` direct, off `langchain-community`) is
unaffected — that swap was about a sunset package, not about scope.

## Rationale

The user's stated priority for this project is code that is quick to read and
reason about, built from tools they are already familiar with, over
minimizing dependency count or maximizing architectural purity. A senior
engineer reading this codebase should recognize `RecursiveCharacterTextSplitter`
or a LangGraph node immediately; a from-scratch reimplementation of the same
algorithm makes them stop and verify it against the familiar version anyway.

## Practical effect (first application)

`core/chunking/recursive.py`'s `RecursiveChunker` now delegates the actual
split decision to `langchain-text-splitters`' `RecursiveCharacterTextSplitter`
(`chunk_size`, `chunk_overlap`, `separators`, `keep_separator="end"`,
`add_start_index=True`), cutting ~70 lines of hand-rolled recursive-descent
splitting (`_atomize`, `_split_on`, `_fixed_windows`) and the now-unused
`SpanChunker.pack()` / `_overlap_tail()` packing helpers. What stays
project-specific, because no generic text-splitting library provides it://
walking a `Document`'s sections in reading order, mapping a chunk back to its
source page, folding a runt trailing chunk into its predecessor, and
constructing the `Chunk` dataclass. `add_start_index=True` recovers each
chunk's character offset in the source text — necessary because page
attribution and the verbatim-text requirement (citations, faithfulness
scoring) need offsets, not just the split strings a library would otherwise
hand back. This was verified empirically (not assumed from documentation)
before being relied on: every returned chunk's `start_index` recovers it
byte-for-byte from the source text via `text[start:start+len(chunk)] ==
chunk`.

`FixedChunker` (`core/chunking/fixed.py`) was left as its existing ~35-line
implementation: it is already at or below the size a library call plus glue
code would be, and it is deliberately the naive baseline the evaluation
harness compares `recursive` against, so there is no concrete library gap to
close there.

## Trade-offs

More third-party surface area and less control over exact algorithmic
behavior than a from-scratch implementation — e.g. matching this project's
"separator stays attached to the piece it terminates" contract required
finding and passing `keep_separator="end"` rather than trusting the library's
default. Accepted deliberately: the project's priority is readability and use
of familiar tools, not minimizing dependencies or owning every algorithm.

## Going forward

Before writing custom logic for a new capability, check whether an
established library already does it, and default to that. Land on custom code
only when there is a concrete, stated reason a library can't be used (not
"custom is more precise" as a default assumption) — record that reason in the
module's docstring or a new ADR the way `recursive.py` and this ADR do here,
so the decision stays inspectable rather than silently drifting back toward
custom implementations over time.
