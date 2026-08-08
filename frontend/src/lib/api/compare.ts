import { apiFetch } from "./client";
import type { ComparisonRequest, JobResponse } from "@/lib/types";

export function requestComparison(request: ComparisonRequest) {
  return apiFetch<JobResponse>("/v1/compare", { method: "POST", body: JSON.stringify(request) });
}
