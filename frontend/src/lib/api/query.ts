import { fetchEventSource } from "@microsoft/fetch-event-source";
import { apiFetch, apiUrl, authHeaders } from "./client";
import type { ErrorEnvelope, QueryRequest, QueryResponse } from "@/lib/types";

/** One non-streamed question. */
export function askQuestion(request: QueryRequest) {
  return apiFetch<QueryResponse>("/v1/query", {
    method: "POST",
    body: JSON.stringify({ ...request, stream: false }),
  });
}

export interface StreamAnswerHandlers {
  onToken: (text: string) => void;
  onDone: (response: QueryResponse) => void;
  onError: (message: string) => void;
  signal?: AbortSignal;
}

/** The streamed form of `askQuestion`: `token` events as the answer is
 * written, then exactly one `done` (the full `QueryResponse`, citations
 * included) or `error`.
 *
 * Never auto-retries. A question is a one-shot action with a real LLM cost
 * behind it -- retrying blind on a dropped connection risks silently
 * re-running it, so any failure (network, non-2xx, or a backend `error`
 * event) is surfaced once via `onError` instead. */
export async function streamAnswer(
  request: QueryRequest,
  { onToken, onDone, onError, signal }: StreamAnswerHandlers,
): Promise<void> {
  try {
    await fetchEventSource(apiUrl("/v1/query?stream=true"), {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(),
      },
      body: JSON.stringify({ ...request, stream: true }),
      signal,
      async onopen(response) {
        if (response.ok) return;
        const body = (await response.json().catch(() => null)) as ErrorEnvelope | null;
        throw new Error(body?.error.message ?? `Request failed (${response.status}).`);
      },
      onmessage(event) {
        if (event.event === "token") {
          onToken(event.data);
        } else if (event.event === "done") {
          onDone(JSON.parse(event.data) as QueryResponse);
        } else if (event.event === "error") {
          const body = JSON.parse(event.data) as ErrorEnvelope;
          throw new Error(body.error.message);
        }
      },
      onerror(error) {
        throw error;
      },
    });
  } catch (error) {
    onError(error instanceof Error ? error.message : "The connection was interrupted.");
  }
}
