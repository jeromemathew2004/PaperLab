"use client";

import { useQuery } from "@tanstack/react-query";
import { getJob } from "@/lib/api/jobs";
import type { JobStatus } from "@/lib/types";

const TERMINAL_STATUSES: ReadonlySet<JobStatus> = new Set(["succeeded", "failed"]);
const POLL_INTERVAL_MS = 2000;

/** Polls `GET /v1/jobs/{id}` every 2s until the job reaches a terminal
 * status. Pass `null`/`undefined` for `jobId` to disable the query, e.g.
 * before an upload has returned one. */
export function useJobPoll(jobId: string | null | undefined) {
  return useQuery({
    queryKey: ["job", jobId],
    queryFn: () => getJob(jobId as string),
    enabled: jobId != null,
    refetchInterval: (query) => {
      const job = query.state.data;
      if (!job || TERMINAL_STATUSES.has(job.status)) return false;
      return POLL_INTERVAL_MS;
    },
  });
}
