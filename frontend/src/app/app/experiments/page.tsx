"use client";

import { useCallback, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Flask, Plus } from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ExperimentComparisonTable } from "@/components/experiments/comparison-table";
import { ExperimentRow } from "@/components/experiments/experiment-row";
import { ExperimentRunWatcher } from "@/components/experiments/experiment-run-watcher";
import { MetricsGrid } from "@/components/experiments/metrics-grid";
import { NewExperimentDialog } from "@/components/experiments/new-experiment-dialog";
import { PendingExperimentRow } from "@/components/experiments/pending-experiment-row";
import {
  experimentsQueryKey,
  useEvaluation,
  useExperiments,
  useRunExperiment,
} from "@/hooks/use-experiments";
import { formatDateTime } from "@/lib/format";
import type { ExperimentRunRequest } from "@/lib/types";

export default function ExperimentsPage() {
  const experimentsQuery = useExperiments();
  const runExperiment = useRunExperiment();
  const queryClient = useQueryClient();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [pendingJobIds, setPendingJobIds] = useState<string[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const experiments = experimentsQuery.data?.items ?? [];
  const selected = experiments.find((experiment) => experiment.id === selectedId) ?? null;
  const evaluationQuery = useEvaluation(selectedId);

  function handleRun(request: ExperimentRunRequest) {
    runExperiment.mutate(request, {
      onSuccess: (job) => setPendingJobIds((prev) => [...prev, job.id]),
      onError: (error) => {
        toast.error(error instanceof Error ? error.message : "Could not start the experiment.");
      },
    });
  }

  const handleSettled = useCallback(
    (
      jobId: string,
      result: { succeeded: true; experimentId: string } | { succeeded: false; error: string },
    ) => {
      setPendingJobIds((prev) => prev.filter((id) => id !== jobId));
      if (result.succeeded) {
        void queryClient.invalidateQueries({ queryKey: experimentsQueryKey });
        setSelectedId(result.experimentId);
        toast.success("Experiment finished", { description: "Scores are ready below." });
      } else {
        toast.error(result.error);
      }
    },
    [queryClient],
  );

  const isEmpty = experiments.length === 0 && pendingJobIds.length === 0;

  return (
    // Stacked below `lg`: a fixed 320px run list next to a metrics grid
    // leaves neither usable on a phone. Above it, the list is a column.
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
      {pendingJobIds.map((jobId) => (
        <ExperimentRunWatcher key={jobId} jobId={jobId} onSettled={handleSettled} />
      ))}

      <div className="flex shrink-0 flex-col border-b border-ink/12 lg:h-full lg:w-80 lg:border-r lg:border-b-0 dark:border-ink/20">
        <div className="flex items-center justify-between gap-2 p-4">
          <div>
            <h1 className="text-sm font-semibold text-ink">Experiments</h1>
            <p className="text-xs text-mist">Score a configuration against the benchmark.</p>
          </div>
          <Button size="sm" onClick={() => setDialogOpen(true)}>
            <Plus size={16} weight="bold" />
            New
          </Button>
        </div>

        <div className="max-h-56 overflow-y-auto px-2 pb-3 lg:max-h-none lg:flex-1">
          {experimentsQuery.isLoading ? (
            <div className="flex flex-col gap-2 px-2 py-1">
              {[0, 1, 2].map((index) => (
                <Skeleton key={index} className="h-12" />
              ))}
              <span className="sr-only" role="status">
                Loading experiments
              </span>
            </div>
          ) : experimentsQuery.isError ? (
            <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-4 py-8 text-center">
              <p className="text-sm text-mist">Couldn&apos;t load experiments.</p>
              <button
                type="button"
                onClick={() => experimentsQuery.refetch()}
                className="rounded text-sm text-verified underline underline-offset-2 focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
              >
                Try again
              </button>
            </div>
          ) : isEmpty ? (
            <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-4 py-8 text-center">
              <Flask size={22} weight="light" className="text-mist" />
              <p className="text-sm text-mist">
                No experiments yet. Run one to score a retriever, reranker, or pipeline against the
                benchmark.
              </p>
            </div>
          ) : (
            <div className="flex flex-col">
              {pendingJobIds.map((jobId) => (
                <PendingExperimentRow key={jobId} jobId={jobId} />
              ))}
              {experiments.map((experiment) => (
                <ExperimentRow
                  key={experiment.id}
                  experiment={experiment}
                  selected={experiment.id === selectedId}
                  onSelect={() => setSelectedId(experiment.id)}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="min-w-0 flex-1 overflow-y-auto p-4 sm:p-6">
        <div className="mx-auto flex max-w-3xl flex-col gap-8">
          {!selected ? (
            <div className="flex flex-col items-center gap-2 py-12 text-center">
              <Flask size={24} weight="light" className="text-mist" />
              <p className="max-w-sm text-sm text-mist">
                {isEmpty
                  ? "Run an experiment to measure whether a retrieval strategy, a reranker, or the agentic pipeline actually helps."
                  : "Select a run to see how it scored."}
              </p>
            </div>
          ) : (
            <section>
              <h2 className="text-lg font-semibold text-ink">
                {[
                  selected.pipeline_config.retriever,
                  selected.pipeline_config.reranker,
                  selected.pipeline_config.pipeline,
                ]
                  .filter(Boolean)
                  .join(" · ") || "Experiment"}
              </h2>
              <p className="mt-1 text-sm text-mist">
                {selected.dataset_ref} · {formatDateTime(selected.created_at)}
              </p>

              <div className="mt-5">
                {evaluationQuery.isLoading ? (
                  <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                    {[0, 1, 2, 3].map((index) => (
                      <Skeleton key={index} className="h-20" />
                    ))}
                  </div>
                ) : evaluationQuery.isError ? (
                  <p className="rounded-lg border border-dashed border-line px-4 py-6 text-center text-sm text-mist">
                    This run has no evaluation yet. Scores are written when the run finishes.
                  </p>
                ) : evaluationQuery.data ? (
                  <MetricsGrid metrics={evaluationQuery.data.metrics} />
                ) : null}
              </div>
            </section>
          )}

          {experiments.length > 1 && (
            <ExperimentComparisonTable
              experiments={experiments}
              selectedId={selectedId}
              onSelect={setSelectedId}
            />
          )}
        </div>
      </div>

      <NewExperimentDialog open={dialogOpen} onOpenChange={setDialogOpen} onRun={handleRun} />
    </div>
  );
}
