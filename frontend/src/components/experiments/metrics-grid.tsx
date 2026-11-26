"use client";

import { Info } from "@phosphor-icons/react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Evaluation } from "@/lib/types";

interface RetrievalStat {
  key: string;
  label: string;
  value: number;
  help: string;
}

interface GenerationStat {
  label: string;
  mean: number;
  std: number;
  observations: number[];
  unit: "percent" | "seconds";
  help: string;
}

const RETRIEVAL_LABELS: Record<string, string> = {
  recall: "Recall",
  precision: "Precision",
  ndcg: "nDCG",
};

/** What each number means, in the terms the benchmark actually defines it.
 * A metrics grid with no definitions is a wall of decimals: a reader cannot
 * tell whether 0.62 is good without knowing that nDCG weights rank position
 * and Recall does not. */
const RETRIEVAL_HELP: Record<string, string> = {
  recall: "Share of the known-relevant passages that appeared in the top k.",
  precision: "Share of the top k passages that are relevant.",
  ndcg: "Ranking quality: relevant passages score more the higher they rank.",
  mrr: "Mean reciprocal rank — how high the first relevant passage lands.",
};

const GENERATION_LABELS: Record<string, string> = {
  faithfulness: "Faithfulness",
  relevance: "Answer relevance",
  latency: "Latency",
};

const GENERATION_UNITS: Record<string, GenerationStat["unit"]> = {
  faithfulness: "percent",
  relevance: "percent",
  latency: "seconds",
};

const GENERATION_HELP: Record<string, string> = {
  faithfulness: "Share of claims an LLM judge could support from the retrieved passages.",
  relevance: "How well the answer addresses the question that was asked.",
  latency: "Wall-clock time for one end-to-end answer.",
};

/** Splits `Evaluation.metrics` -- a flat `Record<string, number | number[]>`
 * keyed by name, since `k` is part of the key (`core.evaluation.experiment`)
 * -- into the two families a run can produce: retrieval is always present,
 * generation (mean/std/observations per stochastic metric) only when the
 * experiment ran a full pipeline rather than scoring retrieval alone. */
function parseMetrics(metrics: Evaluation["metrics"]): {
  retrieval: RetrievalStat[];
  generation: GenerationStat[];
} {
  const retrieval: RetrievalStat[] = [];
  const generationBases: string[] = [];

  for (const [key, value] of Object.entries(metrics)) {
    if (typeof value !== "number") continue;
    if (key === "mrr") {
      retrieval.push({ key, label: "MRR", value, help: RETRIEVAL_HELP.mrr });
      continue;
    }
    const atMatch = /^(recall|precision|ndcg)_at_(\d+)$/.exec(key);
    if (atMatch) {
      retrieval.push({
        key,
        label: `${RETRIEVAL_LABELS[atMatch[1]]}@${atMatch[2]}`,
        value,
        help: RETRIEVAL_HELP[atMatch[1]],
      });
      continue;
    }
    const meanMatch = /^(faithfulness|relevance|latency)_mean$/.exec(key);
    if (meanMatch) generationBases.push(meanMatch[1]);
  }

  const generation: GenerationStat[] = generationBases.map((base) => ({
    label: GENERATION_LABELS[base],
    mean: Number(metrics[`${base}_mean`] ?? 0),
    std: Number(metrics[`${base}_std`] ?? 0),
    observations: (metrics[`${base}_observations`] as number[] | undefined) ?? [],
    unit: GENERATION_UNITS[base],
    help: GENERATION_HELP[base],
  }));

  return { retrieval, generation };
}

function formatStat(value: number, unit: GenerationStat["unit"]): string {
  return unit === "seconds" ? `${value.toFixed(2)}s` : `${(value * 100).toFixed(1)}%`;
}

function MetricLabel({ label, help }: { label: string; help: string }) {
  return (
    <span className="flex items-center gap-1 text-xs text-mist">
      {label}
      <Tooltip>
        <TooltipTrigger
          render={
            <button
              type="button"
              aria-label={`What ${label} measures`}
              className="rounded-full text-mist transition-colors hover:text-ink focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
            >
              <Info size={12} weight="regular" />
            </button>
          }
        />
        <TooltipContent className="max-w-56">{help}</TooltipContent>
      </Tooltip>
    </span>
  );
}

/** A 0-1 metric drawn as a filled track. The bar is not decoration: five
 * bare decimals in a row read as undifferentiated, where five bars make the
 * weak metric in a run visible at a glance -- which is the entire point of
 * scoring more than one. */
function ScoreTile({ label, value, help }: { label: string; value: number; help: string }) {
  const percent = Math.max(0, Math.min(1, value)) * 100;
  return (
    <div className="rounded-lg border border-line px-3 py-2.5">
      <MetricLabel label={label} help={help} />
      <div className="mt-1 text-lg font-medium tabular-nums text-ink">{value.toFixed(3)}</div>
      <div
        role="meter"
        aria-valuenow={Number(value.toFixed(3))}
        aria-valuemin={0}
        aria-valuemax={1}
        aria-label={label}
        className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-muted"
      >
        <div className="h-full rounded-full bg-verified" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

/** Mean ± std over repeated runs, plus the raw observations. `PRD.md` §9
 * requires the spread to be reported, not just the centre: a faithfulness
 * of 0.80 ± 0.02 and one of 0.80 ± 0.25 are entirely different claims, and
 * only the second says the pipeline is unstable. */
function RepeatedStatTile({ stat }: { stat: GenerationStat }) {
  const spread =
    stat.observations.length > 1
      ? `${formatStat(Math.min(...stat.observations), stat.unit)}–${formatStat(
          Math.max(...stat.observations),
          stat.unit,
        )}`
      : null;

  return (
    <div className="rounded-lg border border-line px-3 py-2.5">
      <MetricLabel label={stat.label} help={stat.help} />
      <div className="mt-1 text-lg font-medium tabular-nums text-ink">
        {formatStat(stat.mean, stat.unit)}
        <span className="text-sm font-normal text-mist"> ± {formatStat(stat.std, stat.unit)}</span>
      </div>
      <p className="mt-1 text-[11px] text-mist">
        {stat.observations.length} repeat{stat.observations.length === 1 ? "" : "s"}
        {spread && ` · range ${spread}`}
      </p>
    </div>
  );
}

/** How an experiment scored, as a stat grid rather than the raw JSONB --
 * retrieval metrics are point values, generation metrics are mean ± std
 * over repeated runs (`PRD.md` §9). */
export function MetricsGrid({ metrics }: { metrics: Evaluation["metrics"] }) {
  const { retrieval, generation } = parseMetrics(metrics);

  return (
    <div className="flex flex-col gap-6">
      <section>
        <h3 className="text-sm font-medium text-ink">Retrieval</h3>
        <p className="mt-0.5 text-xs text-mist">
          Scored against the labelled benchmark. Higher is better; all are 0–1.
        </p>
        <div className="mt-2.5 grid grid-cols-2 gap-2 lg:grid-cols-4">
          {retrieval.map((stat) => (
            <ScoreTile key={stat.key} label={stat.label} value={stat.value} help={stat.help} />
          ))}
        </div>
      </section>

      {generation.length > 0 && (
        <section>
          <h3 className="text-sm font-medium text-ink">Generation</h3>
          <p className="mt-0.5 text-xs text-mist">
            LLM-judged at temperature 0 and repeated, reported as mean ± standard deviation.
          </p>
          <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-3">
            {generation.map((stat) => (
              <RepeatedStatTile key={stat.label} stat={stat} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
