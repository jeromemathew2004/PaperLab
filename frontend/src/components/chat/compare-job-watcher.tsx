"use client";

import { useEffect } from "react";
import { useJobPoll } from "@/hooks/use-job-poll";
import type { ComparisonPayload } from "@/lib/types";

export function CompareJobWatcher({
  jobId,
  assistantId,
  onSettled,
}: {
  jobId: string;
  assistantId: string;
  onSettled: (
    jobId: string,
    assistantId: string,
    result: { succeeded: true; payload: ComparisonPayload } | { succeeded: false; error: string },
  ) => void;
}) {
  const { data: job } = useJobPoll(jobId);

  useEffect(() => {
    if (!job) return;
    if (job.status === "succeeded") {
      const envelope = job.result as { payload?: ComparisonPayload } | null;
      if (envelope?.payload) {
        onSettled(jobId, assistantId, { succeeded: true, payload: envelope.payload });
      } else {
        onSettled(jobId, assistantId, { succeeded: false, error: "The comparison finished with no result." });
      }
    } else if (job.status === "failed") {
      onSettled(jobId, assistantId, { succeeded: false, error: job.error ?? "The comparison failed." });
    }
  }, [job, jobId, assistantId, onSettled]);

  return null;
}
