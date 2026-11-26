"use client";

import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useJobPoll } from "@/hooks/use-job-poll";
import { papersQueryKey } from "@/hooks/use-papers";

/** Renders nothing; polls one reindex job and refreshes the library when it
 * settles.
 *
 * Needed because a reindex flips the paper to `processing` only *after* the
 * PDF has been re-parsed and re-chunked -- the slow part -- so for the first
 * stretch of the job the paper row still reads "Indexed" and list polling
 * has no reason to run. Tracking the job is the only signal available in
 * that window. */
export function ReindexJobWatcher({
  jobId,
  onSettled,
}: {
  jobId: string;
  onSettled: (jobId: string) => void;
}) {
  const { data: job } = useJobPoll(jobId);
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!job) return;
    if (job.status === "succeeded") {
      void queryClient.invalidateQueries({ queryKey: papersQueryKey });
      toast.success("Reindexing finished", {
        description: "Metadata, passages and vectors were rebuilt from the stored PDF.",
      });
      onSettled(jobId);
    } else if (job.status === "failed") {
      void queryClient.invalidateQueries({ queryKey: papersQueryKey });
      toast.error(job.error ?? "Reindexing failed.");
      onSettled(jobId);
    }
  }, [job, jobId, onSettled, queryClient]);

  return null;
}
