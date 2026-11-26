import { apiFetch } from "./client";
import type { JobResponse } from "@/lib/types";

export function getJob(jobId: string) {
  return apiFetch<JobResponse>(`/v1/jobs/${jobId}`);
}
