"use client";

import { useEffect } from "react";
import { useJobPoll } from "@/hooks/use-job-poll";
import type { LiteratureReviewPayload } from "@/lib/types";

/** Renders nothing -- just polls one review job and reports back once it
 * reaches a terminal status. One of these per entry in `useChat`'s
 * `pendingReviews`, mirroring how `UploadRow` tracks an ingest job. */
export function ReviewJobWatcher({
  jobId,
  assistantId,
  onSettled,
}: {
  jobId: string;
  assistantId: string;
  onSettled: (
    jobId: string,
    assistantId: string,
    result: { succeeded: true; payload: LiteratureReviewPayload } | { succeeded: false; error: string },
  ) => void;
}) {
  const { data: job } = useJobPoll(jobId);

  useEffect(() => {
    if (!job) return;
    if (job.status === "succeeded") {
      const envelope = job.result as { payload?: LiteratureReviewPayload } | null;
      if (envelope?.payload) {
        onSettled(jobId, assistantId, { succeeded: true, payload: envelope.payload });
      } else {
        onSettled(jobId, assistantId, { succeeded: false, error: "The review finished with no result." });
      }
    } else if (job.status === "failed") {
      onSettled(jobId, assistantId, { succeeded: false, error: job.error ?? "The review failed." });
    }
  }, [job, jobId, assistantId, onSettled]);

  return null;
}
