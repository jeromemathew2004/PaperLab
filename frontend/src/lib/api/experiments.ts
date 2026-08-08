import { apiFetch } from "./client";
import type { Evaluation, Experiment, ExperimentRunRequest, JobResponse, Page } from "@/lib/types";

function pageParams(params: { limit?: number; offset?: number }): string {
  const query = new URLSearchParams();
  if (params.limit != null) query.set("limit", String(params.limit));
  if (params.offset != null) query.set("offset", String(params.offset));
  const qs = query.toString();
  return qs ? `?${qs}` : "";
}

export function runExperiment(request: ExperimentRunRequest) {
  return apiFetch<JobResponse>("/v1/experiments/run", { method: "POST", body: JSON.stringify(request) });
}

export function listExperiments(params: { limit?: number; offset?: number } = {}) {
  return apiFetch<Page<Experiment>>(`/v1/experiments${pageParams(params)}`);
}

export function getExperiment(experimentId: string) {
  return apiFetch<Experiment>(`/v1/experiments/${experimentId}`);
}

export function getEvaluation(experimentId: string) {
  return apiFetch<Evaluation>(`/v1/experiments/${experimentId}/evaluation`);
}
