# Corpus coverage report

`datasets/papers/` holds **17 PDFs**. They are the input to both benchmarks: the
metadata set transcribes their front matter, and the retrieval set is labelled
over their chunks once they are indexed.

This report exists so the corpus grows by **covering a pattern nothing else
covers**, rather than by counting papers. A paper that is a fourth pdfTeX NeurIPS
preprint with a comma-separated author line adds a row and no information.

Everything below is measured, not read off the papers' reputations: the survey
ran the real `extract_metadata` over all 17 files and recorded the PDF
information dictionary, page-one text, and every extracted field.

```
uv run python -c "import pypdf,json;from pathlib import Path;from core.parser.loader import PdfLoader;from core.parser.metadata import extract_metadata;[print(p.name, extract_metadata(pypdf.PdfReader(str(p)).metadata, list(PdfLoader().load(p).pages))) for p in sorted(Path('datasets/papers').glob('*.pdf'))]"
```

## The headline

**Extraction is fully correct on exactly 2 of 17 papers — and those 2 are the
two already in the metadata benchmark.** The benchmark reads 100% across every
field because it contains precisely the papers the parser handles. Six more are
partly right, and nine have two or more fields wrong.

That is not an argument against the benchmark; it is the benchmark's own
`Corpus Size...........2 papers` line doing its job. It is an argument for
choosing the next records from the failures.

## The corpus

Venue is given **as printed on page one**, because that is all the extractor can
see — where a paper's page states no venue, the column says so and names the
publication of record in brackets.

| Paper | Venue on page 1 | Publisher of record | Year | Domain | Authors | Metadata source | Extraction today |
|---|---|---|---|---|---|---|---|
| Attention Is All You Need | 31st Conference on NIPS 2017 | NeurIPS / Curran | 2017 | NLP — architectures | 8 | page text | ✅ all four |
| BERT | Proceedings of NAACL-HLT 2019 | ACL | 2019 | NLP — pretraining | 4 | info dict | ✅ all four |
| Bigtable | To appear in OSDI 2006 | USENIX | 2006 | Distributed systems | 9 | page text (no info dict) | ⚠️ 5/9 authors, venue keeps page number |
| Chain-of-Thought | 36th Conference on NeurIPS 2022 | NeurIPS | 2022 | NLP — prompting | 9 | page text | ❌ title swallows authors, 0 authors |
| ColBERT | ACM SIGIR 2020 footer + DOI | ACM | 2020 | IR — late interaction | 2 | info dict | ⚠️ venue malformed |
| Deep Residual Learning | *none* [CVPR 2016] | IEEE | 2016 | CV — architectures | 4 | info dict | ⚠️ venue + year in `/Subject`, both missed |
| Dense Passage Retrieval | *none*, arXiv stamp [EMNLP 2020] | ACL | 2020 | IR — dense retrieval | 8 | page text | ❌ year 2004, title swallows authors, 4/8 |
| Dynamo | Copyright 2007 ACM … ISBN | ACM | 2007 | Distributed systems | 9 | **junk info dict** | ❌ authors = `Rose`, venue is an ISBN line |
| FlashAttention | *none*, arXiv stamp [NeurIPS 2022] | NeurIPS | 2022 | ML systems | 5 | page text | ⚠️ affiliation letters glued to surnames |
| GPT-3 | *none*, arXiv stamp [NeurIPS 2020] | NeurIPS | 2020 | NLP — LLMs | **31** | page text | ❌ year 2005, title swallows authors, 0 authors |
| ImageNet (AlexNet) | *none* [NIPS 2012] | NeurIPS / Curran | 2012 | CV — classification | 3 | **rich non-standard info dict** | ❌ year 2014 (file's `/ModDate`) |
| LoRA | *none*, arXiv stamp [ICLR 2022] | ICLR | 2021 | NLP — PEFT | 8 | page text | ❌ small-caps title mangled, 0 authors |
| MapReduce | To appear in OSDI 2004 | USENIX | 2004 | Distributed systems | 2 | page text (no info dict) | ⚠️ ligature loss in title, venue keeps page number |
| Mistral 7B | *none*, arXiv stamp | arXiv preprint | 2023 | NLP — LLMs | **18** | page text | ⚠️ 4/18 authors |
| QLoRA | *none*, arXiv stamp [NeurIPS 2023] | NeurIPS | 2023 | NLP — PEFT | 4 | page text | ❌ title swallows authors, 0 authors |
| RAG | *none*, arXiv stamp [NeurIPS 2020] | NeurIPS | 2020 | IR — RAG | 12 | page text | ❌ year 2005, title swallows authors, 0 authors |
| SELF-RAG | `Preprint.` banner [ICLR 2024] | ICLR | 2023 | IR — RAG | 5 | page text | ❌ small-caps title mangled, 0 authors |

## Coverage by dimension

**Publishers of record.** NeurIPS/Curran 6, ACL 2, ACM 2, USENIX 2, ICLR 2,
IEEE 1, arXiv-only 1. **Every one is a CS conference or a preprint.** No journal
article of any kind — no Elsevier, Springer, Nature, Wiley, PLOS, MDPI, JMLR,
bioRxiv. This is the single largest gap in the corpus, because journal front
matter is a different document: a DOI banner, "Received / Revised / Accepted"
date lines, numbered superscript affiliations, a structured abstract, and
publisher-typeset columns rather than a LaTeX preamble.

**PDF producers**, which decide what the text layer looks like far more than the
publisher does: pdfTeX 12, GNU Ghostscript 7.05 2, PyPDF2 1, pyPdf 1, Acrobat
Distiller from Word 1. Publisher-typeset PDFs (InDesign, Arbortext, 3B2) are
absent along with the journals that produce them.

**Years.** 2004, 2006, 2007, 2012, 2016, 2017, 2019, 2020 ×4, 2021, 2022 ×2,
2023 ×3. Nothing from 2024–2026, so no current arXiv identifier and no current
conference template is exercised — and the arXiv-identifier defect below is
year-sensitive, so this matters more than it looks.

**Domains.** NLP/LLM 9, IR/RAG 4, distributed systems 3, CV 2, ML systems 1.
Coherent as a thematic cluster for retrieval (see below), narrow as a test of
layouts: all of it is computer science, so nothing exercises the conventions of
the life sciences, medicine, or physics — which is where the platform's stated
user actually works.

**Author-count distribution.** 2 authors ×2, 3 ×1, 4 ×3, 5 ×2, 8 ×3, 9 ×3,
12 ×1, 18 ×1, 31 ×1. Well spread from 2 to 31, with **no single-author paper** —
and one author is the case every "does this line look like an author list?"
heuristic is weakest on.

**Metadata source.** 12 papers have an empty or absent information dictionary and
are read entirely from page text; 4 have a usable `/Title` and `/Author`; 1
(Dynamo) has a dictionary carrying *wrong* values. The benchmark currently holds
one page-text case and one info-dict case, and **no junk-info case**.

## Parsing challenges, and who covers them

| Challenge | Covered by | In the benchmark? |
|---|---|---|
| Publisher permission notice above the title | Attention | ✅ |
| Proceedings header + bare page number above the title | BERT | ✅ |
| Info dict carries title and authors | BERT, ColBERT, ResNet, ImageNet | ✅ (BERT) |
| One author per line, footnote markers | Attention | ✅ |
| One author per line, **no** markers | ImageNet | ❌ |
| Non-ASCII author names | Attention (Łukasz), RAG (Küttler), Mistral (Lélio, Timothée) | ✅ (Attention) |
| Authors space-separated, no commas | Chain-of-Thought, GPT-3, LoRA, QLoRA, ResNet | ❌ |
| Author block spanning several lines | Bigtable, Dynamo, Mistral, RAG, DPR, GPT-3 | ❌ |
| Block ending `and Werner Vogels` | Dynamo | ❌ |
| Superscript affiliation markers glued to surnames | FlashAttention, DPR | ❌ |
| **Junk `/Title`** (`Microsoft Word - …`) | Dynamo | ❌ (rejection works) |
| **Junk `/Author`** (`Rose`) | Dynamo | ❌ (**not** handled) |
| Non-standard info keys (`/Published`, `/Book`, `/Editors`) | ImageNet | ❌ |
| Venue and year only in `/Subject` | ResNet | ❌ |
| No info dictionary at all | Bigtable, MapReduce | ❌ |
| Small-caps title with inserted spaces | LoRA, QLoRA, SELF-RAG | ❌ |
| Hyphenated line break inside the title | LoRA | ❌ |
| Ligature corruption in the text layer | ColBERT (`Kha/t_tab`), MapReduce (`Simplied`) | ❌ |
| arXiv stamp and no venue line | 9 papers | ❌ |
| `To appear in …` venue with trailing page number | Bigtable, MapReduce | ❌ |
| Venue line that is a copyright/ISBN string | Dynamo | ❌ |
| DOI on page one | ColBERT | ❌ |
| Word-produced PDF | Dynamo | ❌ |

Two of twenty-three challenges are in the benchmark. The corpus already covers
nineteen of them; they are simply untranscribed.

## Defects the survey exposed

Ranked by how wrong the output is, all reproducible from the files on disk:

1. **An arXiv identifier's `YYMM` prefix is read as the publication year.**
   `arXiv:2004.04906v3 [cs.CL] 30 Sep 2020` yields **2004**, because `2004` is
   the first four-digit match on the line and the actual date sits at the end.
   It fires for identifiers from 1901–2012, i.e. papers posted Jan 2019 – Dec
   2020: DPR (2004), GPT-3 (2005), RAG (2005). Three of seventeen papers carry a
   year that is off by fifteen years, and it is in the citation string.
2. **`/ModDate` becomes the publication year.** ImageNet returns **2014**, the
   date the file was re-saved, while `/Published`, `/Date` and `/Created` in the
   same dictionary all say `2012`. The fallback contradicts the module's own
   stated principle that a missing value beats a wrong one.
3. **A junk `/Author` is trusted.** Dynamo's nine authors become `['Rose']`.
   Junk *titles* are already rejected by `_JUNK_TITLE`; there is no equivalent
   for authors, and a single first name passes every name-shaped test.
4. **Space-separated author lines are absorbed into the title.** `_looks_like_authors`
   needs a comma, `and`, or a semicolon to split on, so
   `Jason Wei Xuezhi Wang Dale Schuurmans Maarten Bosma` reads as a title
   continuation. Five papers lose their entire author list this way, and their
   titles become a paragraph.
5. **Only the first author line is read.** `_authors` returns on the first
   matching line, so Bigtable gets 5 of 9, Mistral 4 of 18, DPR 4 of 8.
6. **Affiliation markers survive into names.** `Tri Daoy`, `Christopher Réy`,
   `Danqi Chen‡` — `_FOOTNOTE_MARKER` covers `*∗†‡§¶` and trailing digits, not
   the plain letters (`y`, `z`) that a dagger degrades to in this text layer.
7. **The venue is trimmed by comma only.** `To appear in OSDI 2006 1` keeps the
   page number; ColBERT yields `of Proceedings of the 43rd International ACM
   SIGIR Conference on Research`; Dynamo yields an ISBN line.

Items 1–3 produce *confidently wrong* values, which is the failure mode
`core/parser/metadata.py` says it exists to avoid. Items 4–7 produce visibly
broken ones.

## What to add, and in what order

Each entry names what it newly covers. The first five cover eight untested
patterns and five of the seven defects.

1. **Dynamo** — junk `/Author`, Word-produced PDF, three-line author block ending
   in `and …`, venue that is a copyright/ISBN string. The densest single record
   available, and the only junk-info case in the corpus.
2. **GPT-3** — the arXiv-year defect, the largest author block (31 names over
   seven space-separated lines), title-swallow. One record, three defects.
3. **ImageNet** — non-standard info keys carrying the right year three times
   over, the `/ModDate` defect, one-author-per-line without markers.
4. **ResNet** — venue and year present only in `/Subject`, single-line
   space-separated authors, a PyPDF2-rewritten file.
5. **Mistral 7B** — 18 authors across five comma-separated lines; isolates the
   multi-line author block from every other defect, since its title, venue and
   year are already right.
6. **ColBERT** — ligature corruption in the text layer rescued by the info dict,
   a DOI, an ACM venue line that trims wrongly.
7. **LoRA** — small-caps title with inserted spaces *and* a hyphenated line
   break.
8. **Bigtable** or **MapReduce** — no information dictionary whatsoever, and
   `To appear in` venues.

**Adding these turns the benchmark red, and that is the point.** The sequence is
transcribe → watch it fail → fix the parser → let the floor ratchet up. Floors
are never lowered to accommodate a new case (ADR-0012); a case that cannot be
fixed yet is a recorded failure, not a relaxed threshold.

## What the corpus itself is missing

These need new PDFs — no transcription of the existing 17 can cover them:

- **A journal article.** Elsevier, Springer, Nature, PLOS or Wiley. Brings a DOI
  banner, `Received / Accepted / Published` date lines, numbered superscript
  affiliations, a structured abstract, and a publisher-typeset text layer. The
  largest gap by far: 17 of 17 papers are conference or preprint PDFs.
- **A life-sciences or medical paper.** The platform's stated user is a
  researcher, and biomedical front matter (author lists with numbered
  affiliations, corresponding-author footnotes, ORCID lines) is nothing like a
  CS preprint's.
- **A single-author paper.** No paper in the corpus has one, and one author is
  where every author-block heuristic is weakest.
- **A 2024–2026 paper.** Nothing after 2023, so no current arXiv identifier
  format and no current conference template is exercised.
- **A paper with CJK or Cyrillic author names**, beyond the Latin diacritics
  already present.

Deliberately *not* wanted: scanned or image-only PDFs. `PdfLoader` rejects them
with `NoExtractableTextError` and OCR is out of scope, so a scan would test the
rejection path, which unit tests already cover, and nothing else.

## Retrieval corpus, separately

The same PDFs feed the retrieval benchmark, where the criterion is different:
`PRD.md` §8 asks for ~12–15 **thematically clustered** papers, so that
cross-paper synthesis and contradiction questions have something to work with.

The NLP/IR cluster — Attention, BERT, DPR, ColBERT, RAG, SELF-RAG,
Chain-of-Thought, GPT-3, LoRA, QLoRA, Mistral, FlashAttention — is **12 papers
with genuine overlap** and meets that target on its own. The distributed-systems
trio and the CV pair are valuable for metadata coverage but weak for retrieval:
questions spanning MapReduce and SELF-RAG have no honest answer.

**Only 2 of the 17 are currently indexed**, so the labelled set covers two
papers. Indexing the 12-paper cluster and relabelling is the next step for the
retrieval side; see `benchmarks/retrieval/README.md`.
