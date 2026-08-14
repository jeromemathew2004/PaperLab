"use client";

import { CheckCircle, MinusCircle, WarningCircle } from "@phosphor-icons/react";
import { Skeleton } from "@/components/ui/skeleton";
import { useConfig } from "@/hooks/use-config";
import { useHealth } from "@/hooks/use-health";
import { cn } from "@/lib/utils";

/** What each swappable component in the pipeline does, so the page reads as
 * an explanation of the system rather than a dump of environment variables. */
const ROLE_HELP: Record<string, string> = {
  "Embedding model": "Turns passages and questions into vectors for dense retrieval.",
  Retriever: "How candidate passages are found: dense, lexical (BM25), or hybrid fusion.",
  Reranker: "Re-scores retrieved passages against the question before they reach the prompt.",
  Pipeline: "Linear runs one retrieve-and-answer pass; agentic plans, self-corrects and critiques.",
  "LLM provider": "Which backend generates answers. Swappable by configuration, not by code.",
};

function ActiveRow({
  role,
  value,
  alternatives,
}: {
  role: string;
  value: string;
  alternatives?: string[];
}) {
  const others = (alternatives ?? []).filter((option) => option !== value);
  return (
    <div className="border-b border-line/60 py-3 last:border-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <dt className="text-sm font-medium text-ink">{role}</dt>
        <dd className="font-mono text-sm text-verified-ink">{value}</dd>
      </div>
      <p className="mt-0.5 text-xs leading-relaxed text-mist">{ROLE_HELP[role]}</p>
      {others.length > 0 && (
        <p className="mt-1 text-xs text-mist">
          Also registered: <span className="font-mono">{others.join(", ")}</span>
        </p>
      )}
    </div>
  );
}

/** A read-only view of what this deployment is running.
 *
 * Read-only is the honest shape: the pipeline is configured from the
 * process environment (`AppSettings`) and read back by `GET /v1/config`,
 * which has no counterpart that writes. A settings form here would have to
 * either lie about taking effect or invent an endpoint the backend does not
 * have — so the page shows the active stack, names every registered
 * alternative, and points at the one place a configuration *can* be varied
 * per run: an experiment. */
export default function SystemPage() {
  const configQuery = useConfig();
  const healthQuery = useHealth();
  const config = configQuery.data;
  const health = healthQuery.data;

  return (
    <div className="min-w-0 flex-1 overflow-y-auto p-4 sm:p-6">
      <div className="mx-auto flex max-w-2xl flex-col gap-8">
        <header>
          <h1 className="font-wordmark text-2xl font-semibold text-ink">System</h1>
          <p className="mt-1 max-w-prose text-sm leading-relaxed text-mist">
            The pipeline this deployment is running, and every component registered as an
            alternative. Configuration is read from the server environment, so this is a report,
            not a form — to compare two configurations, run an experiment.
          </p>
        </header>

        <section>
          <h2 className="text-sm font-medium text-ink">Dependencies</h2>
          {healthQuery.isLoading ? (
            <Skeleton className="mt-2 h-14" />
          ) : healthQuery.isError ? (
            <p className="mt-2 flex items-center gap-2 rounded-lg border border-flag/30 bg-flag/5 px-3 py-2 text-sm text-flag">
              <WarningCircle size={15} weight="regular" />
              The API is unreachable from the browser.
            </p>
          ) : health ? (
            <ul className="mt-2 flex flex-wrap gap-2">
              {Object.entries(health.checks).map(([name, verdict]) => {
                const ok = verdict === "ok";
                return (
                  <li
                    key={name}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs",
                      ok
                        ? "border-verified/35 text-verified-ink"
                        : "border-flag/35 bg-flag/5 text-flag",
                    )}
                  >
                    {ok ? (
                      <CheckCircle size={13} weight="fill" className="text-verified" />
                    ) : (
                      <WarningCircle size={13} weight="fill" />
                    )}
                    <span className="capitalize">{name}</span>
                    {!ok && <span className="font-mono">{verdict}</span>}
                  </li>
                );
              })}
            </ul>
          ) : null}
        </section>

        <section>
          <h2 className="text-sm font-medium text-ink">Active pipeline</h2>
          {configQuery.isLoading ? (
            <div className="mt-2 flex flex-col gap-2">
              {[0, 1, 2, 3].map((index) => (
                <Skeleton key={index} className="h-12" />
              ))}
            </div>
          ) : configQuery.isError ? (
            <p className="mt-2 text-sm text-mist">Couldn&apos;t read the server configuration.</p>
          ) : config ? (
            <dl className="mt-1">
              <ActiveRow
                role="Embedding model"
                value={config.embedding_model}
                alternatives={config.available.embeddings}
              />
              <ActiveRow
                role="Retriever"
                value={config.retriever}
                alternatives={config.available.retrieval}
              />
              <ActiveRow
                role="Reranker"
                value={config.reranker ?? "none"}
                alternatives={config.available.reranking}
              />
              <ActiveRow
                role="Pipeline"
                value={config.pipeline}
                alternatives={config.available.pipeline}
              />
              <ActiveRow
                role="LLM provider"
                value={
                  config.llm_model ? `${config.llm_provider} · ${config.llm_model}` : config.llm_provider
                }
              />
            </dl>
          ) : null}
        </section>

        {config && (
          <section>
            <h2 className="text-sm font-medium text-ink">Model providers</h2>
            <p className="mt-0.5 text-xs leading-relaxed text-mist">
              Every registered provider and whether this server holds credentials for it. Only the
              available ones can answer; the server reports presence, never the key itself.
            </p>
            <ul className="mt-2.5 flex flex-col gap-1.5">
              {Object.entries(config.llm_providers).map(([name, usable]) => (
                <li
                  key={name}
                  className="flex items-center justify-between gap-3 rounded-lg border border-line px-3 py-2"
                >
                  <span className="flex items-center gap-2 text-sm">
                    <span className="font-mono text-ink">{name}</span>
                    {name === config.llm_provider && (
                      <span className="rounded-full bg-verified/15 px-1.5 py-0.5 text-[11px] font-medium text-verified-ink">
                        active
                      </span>
                    )}
                  </span>
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 text-xs",
                      usable ? "text-verified-ink" : "text-mist",
                    )}
                  >
                    {usable ? (
                      <>
                        <CheckCircle size={13} weight="fill" className="text-verified" />
                        available
                      </>
                    ) : (
                      <>
                        <MinusCircle size={13} weight="regular" />
                        no credentials
                      </>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
