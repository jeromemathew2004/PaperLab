"use client";

import { useMemo } from "react";
import { useQueries } from "@tanstack/react-query";
import { getEvaluation } from "@/lib/api/experiments";
import { experimentsQueryKey } from "@/hooks/use-experiments";
import { formatShortDate } from "@/lib/format";
import type { Evaluation, Experiment } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Column order, and how each is rendered. Retrieval first because that is
 * what the project's thesis compares; latency last because it is the only
 * one where lower wins. */
const COLUMN_ORDER = ["recall_at_", "precision_at_", "ndcg_at_", "mrr", "faithfulness_mean", "relevance_mean", "latency_mean"];

interface Column {
  key: string;
  label: string;
  /** Lower is better -- only latency. Everything else is a 0-1 score. */
  lowerIsBetter: boolean;
  format: (value: number) => string;
}

function toColumn(key: string): Column {
  if (key === "mrr") {
    return { key, label: "MRR", lowerIsBetter: false, format: (v) => v.toFixed(3) };
  }
  if (key === "latency_mean") {
    return { key, label: "Latency", lowerIsBetter: true, format: (v) => `${v.toFixed(2)}s` };
  }
  if (key === "faithfulness_mean") {
    return { key, label: "Faithful.", lowerIsBetter: false, format: (v) => v.toFixed(3) };
  }
  if (key === "relevance_mean") {
    return { key, label: "Relevance", lowerIsBetter: false, format: (v) => v.toFixed(3) };
  }
  const match = /^(recall|precision|ndcg)_at_(\d+)$/.exec(key);
  if (match) {
    const name = { recall: "Recall", precision: "Precision", ndcg: "nDCG" }[match[1]] ?? match[1];
    return {
      key,
      label: `${name}@${match[2]}`,
      lowerIsBetter: false,
      format: (v) => v.toFixed(3),
    };
  }
  return { key, label: key, lowerIsBetter: false, format: (v) => v.toFixed(3) };
}

function configLabel(experiment: Experiment): string {
  const config = experiment.pipeline_config;
  return (
    [config.retriever, config.reranker, config.pipeline].filter(Boolean).join(" · ") ||
    "unspecified"
  );
}

/** Every scored run side by side, with the best cell per column marked.
 *
 * This is the view the whole evaluation subsystem exists to produce: an
 * experiment read on its own says "hybrid retrieval scored 0.71", which is
 * not a finding. The finding is "hybrid beats dense by 0.09 nDCG on the same
 * benchmark at the same k", and that only exists in a comparison.
 *
 * Runs scored at different depths keep separate columns (Recall@5 and
 * Recall@10 are not comparable) rather than being silently merged. */
export function ExperimentComparisonTable({
  experiments,
  selectedId,
  onSelect,
}: {
  experiments: Experiment[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const evaluationQueries = useQueries({
    queries: experiments.map((experiment) => ({
      queryKey: [...experimentsQueryKey, experiment.id, "evaluation"],
      queryFn: () => getEvaluation(experiment.id),
    })),
  });

  const rows = useMemo(
    () =>
      experiments.map((experiment, index) => ({
        experiment,
        // A 404 here means "queued or still running", not an error worth
        // showing: the run and its score are written atomically, so an
        // experiment with no evaluation simply has not finished scoring.
        evaluation: evaluationQueries[index]?.data as Evaluation | undefined,
        isLoading: evaluationQueries[index]?.isLoading ?? false,
      })),
    [experiments, evaluationQueries],
  );

  const columns = useMemo(() => {
    const keys = new Set<string>();
    for (const row of rows) {
      for (const [key, value] of Object.entries(row.evaluation?.metrics ?? {})) {
        if (typeof value === "number") keys.add(key);
      }
    }
    return [...keys]
      .filter((key) => COLUMN_ORDER.some((prefix) => key.startsWith(prefix)))
      .sort(
        (a, b) =>
          COLUMN_ORDER.findIndex((prefix) => a.startsWith(prefix)) -
            COLUMN_ORDER.findIndex((prefix) => b.startsWith(prefix)) || a.localeCompare(b),
      )
      .map(toColumn);
  }, [rows]);

  const best = useMemo(() => {
    const winners = new Map<string, number>();
    for (const column of columns) {
      const values = rows
        .map((row) => row.evaluation?.metrics[column.key])
        .filter((value): value is number => typeof value === "number");
      if (values.length < 2) continue;
      winners.set(column.key, column.lowerIsBetter ? Math.min(...values) : Math.max(...values));
    }
    return winners;
  }, [columns, rows]);

  if (columns.length === 0) return null;

  return (
    <section>
      <h2 className="text-sm font-medium text-ink">All runs</h2>
      <p className="mt-0.5 text-xs text-mist">
        Best value in each column is highlighted. Metrics scored at different depths are kept in
        separate columns — they are not comparable.
      </p>
      {/* No negative margins here. `-mx-4 px-4` makes this element's border
          box wider than its parent's content box, and since the parent's
          overflow is visible the extra width escapes to the document -- the
          whole page scrolled sideways on a phone instead of just the table.
          A plain `overflow-x-auto` keeps the scrolling where it belongs. */}
      <div className="mt-2.5 w-full overflow-x-auto">
        {/* `relative` is load-bearing, not cosmetic. The `sr-only` spans in
            the caption and the winning cells are `position: absolute`, and an
            absolutely positioned box is clipped by an ancestor scroll
            container only if its *containing block* is inside it. Without a
            positioned ancestor they resolved against the initial containing
            block, escaped this scroller at the table's scrolled-out x offset,
            and stretched the document -- the whole page scrolled sideways on
            a phone because of two invisible one-pixel spans. */}
        <table className="relative w-full min-w-[40rem] border-collapse text-sm">
          <caption className="sr-only">
            Evaluation metrics for every experiment, one run per row
          </caption>
          <thead>
            <tr className="border-b border-line text-xs text-mist">
              <th scope="col" className="py-2 pr-3 text-left font-medium">
                Configuration
              </th>
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  className="py-2 pr-3 text-right font-medium whitespace-nowrap"
                >
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ experiment, evaluation, isLoading }) => (
              <tr
                key={experiment.id}
                onClick={() => onSelect(experiment.id)}
                className={cn(
                  "cursor-pointer border-b border-line/60 transition-colors last:border-0 hover:bg-muted",
                  experiment.id === selectedId && "bg-verified/10",
                )}
              >
                <th scope="row" className="py-2 pr-3 text-left font-normal">
                  <span className="block text-ink">{configLabel(experiment)}</span>
                  <span className="block text-xs text-mist">
                    {formatShortDate(experiment.created_at)}
                  </span>
                </th>
                {columns.map((column) => {
                  const value = evaluation?.metrics[column.key];
                  const isNumber = typeof value === "number";
                  const isBest = isNumber && best.get(column.key) === value;
                  return (
                    <td
                      key={column.key}
                      className={cn(
                        "py-2 pr-3 text-right tabular-nums",
                        isBest ? "font-semibold text-verified-ink" : "text-ink",
                      )}
                    >
                      {isNumber ? (
                        <>
                          {column.format(value)}
                          {isBest && <span className="sr-only"> (best)</span>}
                        </>
                      ) : (
                        <span className="text-mist">{isLoading ? "…" : "—"}</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
