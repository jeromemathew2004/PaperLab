"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getEvaluation, getExperiment, listExperiments, runExperiment } from "@/lib/api/experiments";

export const experimentsQueryKey = ["experiments"] as const;

export function useExperiments(params: { limit?: number; offset?: number } = {}) {
  return useQuery({
    queryKey: [...experimentsQueryKey, params],
    queryFn: () => listExperiments(params),
  });
}

export function useExperiment(experimentId: string | null) {
  return useQuery({
    queryKey: [...experimentsQueryKey, experimentId],
    queryFn: () => getExperiment(experimentId as string),
    enabled: experimentId != null,
  });
}

/** An experiment's score. `enabled` stays false until the caller knows the
 * experiment has actually been evaluated -- the endpoint 404s otherwise,
 * which is correct (see `api.routers.experiments.get_evaluation`) but not
 * something to poll into by default. */
export function useEvaluation(experimentId: string | null) {
  return useQuery({
    queryKey: [...experimentsQueryKey, experimentId, "evaluation"],
    queryFn: () => getEvaluation(experimentId as string),
    enabled: experimentId != null,
  });
}

export function useRunExperiment() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: runExperiment,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: experimentsQueryKey });
    },
  });
}
