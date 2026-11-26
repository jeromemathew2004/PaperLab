import { apiFetch } from "./client";
import type { JobResponse, LiteratureReviewRequest } from "@/lib/types";

/** Queues a literature review across the indexed corpus. Job-based -- a
 * review runs a retrieval agent per paper plus one synthesis, minutes on a
 * local model, so poll the returned job via `useJobPoll`. */
export function requestLiteratureReview(request: LiteratureReviewRequest) {
  return apiFetch<JobResponse>("/v1/literature-review", {
    method: "POST",
    body: JSON.stringify(request),
  });
}
