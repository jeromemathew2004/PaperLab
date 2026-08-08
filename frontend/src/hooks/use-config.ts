"use client";

import { useQuery } from "@tanstack/react-query";
import { getConfig } from "@/lib/api/config";

/** The active pipeline configuration and every registered alternative --
 * static enough for the default `staleTime` of 0 to be wasteful, since it
 * only changes when the process restarts with different settings. */
export function useConfig() {
  return useQuery({
    queryKey: ["config"],
    queryFn: getConfig,
    staleTime: 5 * 60 * 1000,
  });
}
