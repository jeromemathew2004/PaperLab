import { apiFetch, apiUrl, authHeaders, ApiError } from "./client";
import type {
  Chunk,
  JobResponse,
  Page,
  Paper,
  PaperSummary,
  ReindexRequest,
  UploadResponse,
} from "@/lib/types";

function pageParams(params: { limit?: number; offset?: number }): string {
  const query = new URLSearchParams();
  if (params.limit != null) query.set("limit", String(params.limit));
  if (params.offset != null) query.set("offset", String(params.offset));
  const qs = query.toString();
  return qs ? `?${qs}` : "";
}

export function listPapers(params: { limit?: number; offset?: number } = {}) {
  return apiFetch<Page<PaperSummary>>(`/v1/papers${pageParams(params)}`);
}

export function getPaper(paperId: string) {
  return apiFetch<Paper>(`/v1/papers/${paperId}`);
}

export function listChunks(paperId: string, params: { limit?: number; offset?: number } = {}) {
  return apiFetch<Page<Chunk>>(`/v1/papers/${paperId}/chunks${pageParams(params)}`);
}

export function uploadPaper(file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiFetch<UploadResponse>("/v1/papers/upload", { method: "POST", body: form });
}

export function deletePaper(paperId: string) {
  return apiFetch<void>(`/v1/papers/${paperId}`, { method: "DELETE" });
}

export function reindexPaper(paperId: string, request: ReindexRequest = {}) {
  return apiFetch<JobResponse>(`/v1/papers/${paperId}/reindex`, {
    method: "POST",
    body: JSON.stringify(request),
  });
}

/** The paper's original PDF, as a `Blob` -- not `apiFetch`, since that always
 * parses the response as JSON. A plain `<iframe src>` can't carry the
 * `X-API-Key` header either, which is why this goes through `fetch` directly
 * rather than pointing a viewer straight at the endpoint URL. */
export async function fetchPaperFile(paperId: string): Promise<Blob> {
  const response = await fetch(apiUrl(`/v1/papers/${paperId}/file`), {
    headers: authHeaders(),
  });
  if (!response.ok) {
    throw new ApiError(response.status, "file_unavailable", "Could not load the PDF.");
  }
  return response.blob();
}
