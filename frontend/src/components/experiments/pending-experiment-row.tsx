"use client";

import { Spinner } from "@phosphor-icons/react";
import { useJobPoll } from "@/hooks/use-job-poll";

/** Purely presentational -- polls the same job `ExperimentRunWatcher` does
 * (react-query dedupes by query key, so mounting both costs no extra
 * request) just to render its live `detail` while the run is still in
 * flight and has no `Experiment` row of its own yet. */
export function PendingExperimentRow({ jobId }: { jobId: string }) {
  const { data: job } = useJobPoll(jobId);
  if (!job || job.status === "succeeded" || job.status === "failed") return null;

  const parts = [job.detail.retriever, job.detail.reranker, job.detail.pipeline].filter(Boolean);

  return (
    <div className="flex items-center gap-2 px-2 py-2.5">
      <Spinner size={12} weight="bold" className="shrink-0 animate-spin text-mist" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-ink">{parts.join(" · ") || "Running experiment"}</p>
        <p className="truncate text-xs text-mist">{job.status === "queued" ? "Queued…" : "Running…"}</p>
      </div>
    </div>
  );
}
