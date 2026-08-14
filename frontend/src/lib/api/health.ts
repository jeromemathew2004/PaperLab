import { apiUrl, authHeaders, ApiError } from "./client";
import type { ReadinessResponse } from "@/lib/types";

/** Whether each dependency the API needs can be reached right now.
 *
 * Not `apiFetch`: readiness answers **503 with a populated body** when a
 * dependency is down, and that body is the answer -- naming which dependency
 * failed is the whole point of the endpoint. Treating it as a transport
 * error would throw away the one piece of information worth having. Anything
 * that is not a 200 or a 503 is a genuine failure and still raises.
 *
 * Unauthenticated by design (`EXEMPT_PATHS`): a probe that needs a secret
 * fails during exactly the incident it exists to detect. */
export async function getReadiness(): Promise<ReadinessResponse> {
  const response = await fetch(apiUrl("/v1/ready"), { headers: authHeaders() });
  if (!response.ok && response.status !== 503) {
    throw new ApiError(response.status, "readiness_unavailable", response.statusText);
  }
  return (await response.json()) as ReadinessResponse;
}
