import {
  Brain,
  MagnifyingGlass,
  SortAscending,
  Stack,
} from "@phosphor-icons/react/dist/ssr";

const RETRIEVAL_ITEMS = [
  {
    icon: MagnifyingGlass,
    title: "Dense, lexical, and hybrid retrieval",
    body: "Compare embedding search against BM25 and reciprocal-rank fusion on the same question.",
  },
  {
    icon: SortAscending,
    title: "Cross-encoder reranking",
    body: "Retrieved passages are re-scored against the question before anything reaches the answer.",
  },
  {
    icon: Stack,
    title: "Literature review and paper comparison",
    body: "Ask for a review across your library, or compare two papers on methods, results, and conclusions, each with citations back to the source.",
  },
] as const;

export function Capabilities() {
  return (
    <section id="capabilities" className="scroll-mt-16 border-t border-line py-20">
      <div className="mx-auto max-w-6xl px-6">
        <h2 className="max-w-md text-2xl font-normal tracking-[-0.015em] text-ink sm:text-3xl">
          Built for reading papers carefully, not skimming them
        </h2>

        <div className="mt-12 grid grid-cols-1 gap-x-12 gap-y-10 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <Brain size={22} weight="regular" className="text-verified" />
            <h3 className="mt-4 text-lg font-medium text-ink">
              Multi-agent research mode
            </h3>
            <p className="mt-2 text-[15px] leading-relaxed text-mist">
              For harder questions, a research agent plans sub-questions,
              retrieves for each in parallel, grades its own results, and
              rewrites a query that comes back empty. A critique pass then
              checks every citation before you see the answer.
            </p>
          </div>

          <div className="divide-y divide-line lg:col-span-7">
            {RETRIEVAL_ITEMS.map(({ icon: Icon, title, body }) => (
              <div key={title} className="flex gap-4 py-5 first:pt-0 last:pb-0">
                <Icon
                  size={20}
                  weight="regular"
                  className="mt-0.5 shrink-0 text-verified"
                />
                <div>
                  <h3 className="text-[15px] font-medium text-ink">{title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-mist">
                    {body}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
