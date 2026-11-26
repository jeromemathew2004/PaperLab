import {
  Brain,
  ChartLineUp,
  FileArrowUp,
  MagnifyingGlass,
  Quotes,
  Scales,
  SortAscending,
  Stack,
  Swap,
  Timer,
} from "@phosphor-icons/react/dist/ssr";

/** Grouped rather than listed flat: ten equal tiles read as a feature dump,
 * where four stages of one pipeline read as a system. The order is the order
 * a document actually moves through -- in, found, answered, measured. */
const GROUPS = [
  {
    heading: "Ingestion",
    lead: "A PDF becomes a searchable, citable corpus.",
    items: [
      {
        icon: FileArrowUp,
        title: "Parsing and chunking",
        body: "Text, page numbers and section structure are extracted, then split into passages that stay whole enough to cite.",
      },
      {
        icon: Timer,
        title: "Asynchronous indexing",
        body: "Ingestion, reviews, comparisons and evaluation runs are queued jobs with pollable status, not held-open requests.",
      },
    ],
  },
  {
    heading: "Retrieval",
    lead: "Three strategies, compared rather than assumed.",
    items: [
      {
        icon: MagnifyingGlass,
        title: "Dense, lexical and hybrid",
        body: "Embedding search, BM25, and reciprocal-rank fusion of both — selectable, and measurable against each other.",
      },
      {
        icon: SortAscending,
        title: "Cross-encoder reranking",
        body: "Retrieved passages are re-scored against the question before any of them reach the prompt.",
      },
      {
        icon: Swap,
        title: "Versioned embeddings",
        body: "Vector collections are namespaced per model, so changing embedder is an explicit reindex, never a silent reuse.",
      },
    ],
  },
  {
    heading: "Answering",
    lead: "Every claim resolves to a passage.",
    items: [
      {
        icon: Quotes,
        title: "Citation-backed answers",
        body: "Each marker opens the exact indexed passage behind it, with its paper, section and page.",
      },
      {
        icon: Brain,
        title: "Multi-agent research mode",
        body: "For harder questions a research agent plans sub-questions, retrieves for each in parallel, grades its own results, and rewrites a query that comes back empty. A critique pass checks the citations before you see the answer.",
      },
      {
        icon: Stack,
        title: "Literature review",
        body: "A synthesis across the corpus: shared findings, contradictions, and how the methodologies differ.",
      },
      {
        icon: Scales,
        title: "Paper comparison",
        body: "Two or more papers set against each other on methods, results and conclusions, each point cited.",
      },
    ],
  },
  {
    heading: "Evaluation",
    lead: "The part that makes the rest a claim rather than a demo.",
    items: [
      {
        icon: ChartLineUp,
        title: "Benchmarked retrieval and generation",
        body: "Recall@k, Precision@k, MRR and nDCG against a hand-validated benchmark; Faithfulness, Answer Relevance and latency judged at temperature 0 and reported as mean ± standard deviation over repeated runs.",
      },
      {
        icon: Swap,
        title: "Swappable model providers",
        body: "Local Ollama by default, or any OpenAI-compatible endpoint by configuration — with light and heavy tiers assigned per role.",
      },
    ],
  },
] as const;

export function Capabilities() {
  return (
    <section id="capabilities" className="scroll-mt-16 border-t border-line py-16 sm:py-20">
      <div className="mx-auto max-w-6xl px-6">
        <h2 className="font-wordmark text-2xl font-semibold tracking-[-0.015em] text-ink sm:text-3xl">
          What it does
        </h2>
        <p className="mt-2 max-w-prose text-[15px] leading-relaxed text-mist">
          A retrieval pipeline whose every stage is swappable, and an evaluation harness that says
          whether swapping it helped.
        </p>

        <div className="mt-10 flex flex-col gap-10">
          {GROUPS.map((group) => (
            <div
              key={group.heading}
              className="grid grid-cols-1 gap-x-10 gap-y-5 border-t border-line pt-6 lg:grid-cols-[14rem_1fr]"
            >
              <div>
                <h3 className="font-mono text-xs tracking-wide text-verified uppercase">
                  {group.heading}
                </h3>
                <p className="mt-1.5 text-sm leading-relaxed text-mist">{group.lead}</p>
              </div>

              <ul className="grid grid-cols-1 gap-x-8 gap-y-6 sm:grid-cols-2">
                {group.items.map(({ icon: Icon, title, body }) => (
                  <li key={title}>
                    <h4 className="flex items-center gap-2 text-[15px] font-medium text-ink">
                      <Icon size={17} weight="regular" aria-hidden className="shrink-0 text-verified" />
                      {title}
                    </h4>
                    <p className="mt-1.5 text-sm leading-relaxed text-mist">{body}</p>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
