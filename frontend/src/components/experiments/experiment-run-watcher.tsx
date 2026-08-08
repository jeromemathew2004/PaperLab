"use client";

import { useEffect } from "react";
import { useJobPoll } from "@/hooks/use-job-poll";

/** Polls a running experiment job, the same pattern `UploadRow` and the
 * chat job watchers use. An experiment differs from a review or comparison
 * in what a success carries: `result_ref` names the new `Experiment` row
 * rather than embedding a document, since an experiment is an entity with
 * its own home (`GET /v1/experiments/{id}`) -- see `core.tasks.run_experiment`. */
export function ExperimentRunWatcher({
  jobId,
  onSettled,
}: {
  jobId: string;
  onSettled: (jobId: string, result: { succeeded: true; experimentId: string } | { succeeded: false; error: string }) => void;
}) {
  const { data: job } = useJobPoll(jobId);

  useEffect(() => {
    if (!job) return;
    if (job.status === "succeeded") {
      if (job.result_ref) {
        onSettled(jobId, { succeeded: true, experimentId: job.result_ref });
      } else {
        onSettled(jobId, { succeeded: false, error: "The experiment finished with no result." });
      }
    } else if (job.status === "failed") {
      onSettled(jobId, { succeeded: false, error: job.error ?? "The experiment failed." });
    }
  }, [job, jobId, onSettled]);

  return null;
}
