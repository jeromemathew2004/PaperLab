"use client";

import { ArrowUpRight, FileArrowUp, Scales, Stack } from "@phosphor-icons/react";
import { useConfig } from "@/hooks/use-config";
import { usePapers } from "@/hooks/use-papers";

/** Question shapes this corpus can actually answer, phrased so each one
 * exercises a different retrieval behaviour rather than three variations of
 * the same lookup. Not tied to any particular paper -- they are prompts to
 * think with, and a wrong-sounding suggestion about a paper the user does
 * have is worse than a general one. */
const STARTERS = [
  "What problem does this work claim to solve, and what evidence is offered?",
  "How do the evaluation setups differ across these papers?",
  "What limitations do the authors acknowledge themselves?",
] as const;

/** The first screen of the workspace. It has one job beyond looking tidy:
 * say what the system will do with a question, since "grounded answer with
 * citations" and "chatbot" look identical until the first answer arrives. */
export function EmptyState({ onAsk }: { onAsk: (question: string) => void }) {
  const papersQuery = usePapers();
  const configQuery = useConfig();
  const papers = papersQuery.data?.items ?? [];
  const readyCount = papers.filter((paper) => paper.status === "ready").length;
  const config = configQuery.data;

  const hasCorpus = readyCount > 0;

  return (
    <div className="w-full max-w-2xl">
      <h1 className="font-wordmark text-2xl font-semibold text-ink sm:text-3xl">
        {hasCorpus ? "Ask your library" : "Add a paper to begin"}
      </h1>
      <p className="mt-2 max-w-prose text-[15px] leading-relaxed text-mist">
        {hasCorpus ? (
          <>
            {readyCount} paper{readyCount === 1 ? "" : "s"} indexed and searchable. Every answer
            resolves each claim to the passage behind it, so you can check it without leaving the
            page.
          </>
        ) : (
          <>
            Drop a PDF here or use the <span className="text-ink">+</span> button. It is parsed,
            its metadata extracted, split into passages, embedded and indexed — then it is
            searchable and citable.
          </>
        )}
      </p>

      {hasCorpus && (
        <ul className="mt-6 flex flex-col gap-1.5">
          {STARTERS.map((starter) => (
            <li key={starter}>
              <button
                type="button"
                onClick={() => onAsk(starter)}
                className="group flex w-full items-start gap-2 rounded-lg border border-line px-3 py-2.5 text-left text-sm text-ink transition-colors hover:border-verified/40 hover:bg-verified/5 focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
              >
                <span className="min-w-0 flex-1">{starter}</span>
                <ArrowUpRight
                  size={14}
                  weight="bold"
                  className="mt-0.5 shrink-0 text-mist transition-colors group-hover:text-verified"
                />
              </button>
            </li>
          ))}
        </ul>
      )}

      <dl className="mt-6 grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-3">
        <div>
          <dt className="flex items-center gap-1.5 text-sm font-medium text-ink">
            <FileArrowUp size={14} weight="regular" className="text-verified" />
            Ask
          </dt>
          <dd className="mt-0.5 text-xs leading-relaxed text-mist">
            A cited answer over every indexed paper, or a filtered subset.
          </dd>
        </div>
        <div>
          <dt className="flex items-center gap-1.5 text-sm font-medium text-ink">
            <Stack size={14} weight="regular" className="text-verified" />
            Review
          </dt>
          <dd className="mt-0.5 text-xs leading-relaxed text-mist">
            A synthesis across the corpus: findings, contradictions, methods.
          </dd>
        </div>
        <div>
          <dt className="flex items-center gap-1.5 text-sm font-medium text-ink">
            <Scales size={14} weight="regular" className="text-verified" />
            Compare
          </dt>
          <dd className="mt-0.5 text-xs leading-relaxed text-mist">
            Two or more papers set against each other, with citations.
          </dd>
        </div>
      </dl>

      {config && (
        <p className="mt-6 border-t border-line pt-3 font-mono text-[11px] text-mist">
          {config.retriever} retrieval
          {config.reranker ? ` · ${config.reranker}` : " · no reranker"} · {config.embedding_model}{" "}
          · {config.pipeline} pipeline · {config.llm_model ?? config.llm_provider}
        </p>
      )}
    </div>
  );
}
