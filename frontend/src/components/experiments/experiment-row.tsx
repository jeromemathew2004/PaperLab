"use client";

import { Badge } from "@/components/ui/badge";
import { formatShortDate } from "@/lib/format";
import type { Experiment } from "@/lib/types";
import { cn } from "@/lib/utils";

function datasetLabel(datasetRef: string): string {
  const parts = datasetRef.split(/[/\\]/);
  return parts[parts.length - 1] || datasetRef;
}

export function ExperimentRow({
  experiment,
  selected,
  onSelect,
}: {
  experiment: Experiment;
  selected: boolean;
  onSelect: () => void;
}) {
  const config = experiment.pipeline_config;

  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        "flex w-full flex-col items-start gap-1.5 rounded-md px-2 py-2.5 text-left transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none",
        selected && "bg-verified/10",
      )}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        {config.retriever && (
          <Badge variant="outline" className="text-[11px] font-normal">
            {config.retriever}
          </Badge>
        )}
        {config.reranker && (
          <Badge variant="outline" className="text-[11px] font-normal">
            {config.reranker}
          </Badge>
        )}
        {config.pipeline && (
          <Badge variant="outline" className="border-verified/40 text-[11px] font-normal text-verified-ink">
            {config.pipeline}
          </Badge>
        )}
      </div>
      <p className="truncate text-xs text-mist">
        {datasetLabel(experiment.dataset_ref)} · {formatShortDate(experiment.created_at)}
      </p>
    </button>
  );
}
