"use client";

import { useQuery } from "@tanstack/react-query";
import { getReadiness } from "@/lib/api/health";

/** Whether Postgres and Redis are reachable from the API process.
 *
 * Worth a short stale time rather than the app default: this is the one
 * query whose entire purpose is to be current, and it is also the answer to
 * "why did my upload never leave the queue" (a dead Redis) -- a stale "ok"
 * there is worse than no answer. */
export function useHealth() {
  return useQuery({
    queryKey: ["readiness"],
    queryFn: getReadiness,
    staleTime: 10_000,
    refetchInterval: 30_000,
  });
}
