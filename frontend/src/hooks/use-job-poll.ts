"use client";

import { useQuery } from "@tanstack/react-query";
import { getJob } from "@/lib/api/jobs";
import type { JobStatus } from "@/lib/types";

const TERMINAL_STATUSES: ReadonlySet<JobStatus> = new Set(["succeeded", "failed"]);
const POLL_INTERVAL_MS = 2000;

/** Polls `GET /v1/jobs/{id}` every 2s until the job reaches a terminal
 * status. Pass `null`/`undefined` for `jobId` to disable the query, e.g.
 * before an upload has returned one.
 *
 * Polling continues while there is no data yet, not just between successful
 * reads: a job row is written before the queue picks it up, so an early poll
 * can lose a race and 404, and a worker box that hiccups can drop one
 * response. Stopping on "no data" would strand the row forever — a spinner
 * that never resolves — where retrying costs one request every two seconds.
 *
 * `refetchIntervalInBackground` because ingest, review, comparison and
 * experiment runs all take minutes: a user who switches tabs while one runs
 * should come back to a finished job, not a frozen one. */
export function useJobPoll(jobId: string | null | undefined) {
  return useQuery({
    queryKey: ["job", jobId],
    queryFn: () => getJob(jobId as string),
    enabled: jobId != null,
    refetchInterval: (query) => {
      const job = query.state.data;
      if (job && TERMINAL_STATUSES.has(job.status)) return false;
      return POLL_INTERVAL_MS;
    },
    refetchIntervalInBackground: true,
  });
}
