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
  /** Called instead of `onError` when `signal` was the reason the stream
   * ended -- the caller asked to stop, not a real failure. */
  onAborted?: () => void;
  signal?: AbortSignal;
}

/** The streamed form of `askQuestion`: `token` events as the answer is
 * written, then exactly one `done` (the full `QueryResponse`, citations
 * included) or `error`.
 *
 * Never auto-retries. A question is a one-shot action with a real LLM cost
 * behind it -- retrying blind on a dropped connection risks silently
 * re-running it, so any failure (network, non-2xx, or a backend `error`
 * event) is surfaced once via `onError` instead.
 *
 * `openWhenHidden` is what actually enforces that. `fetchEventSource`
 * otherwise installs a `visibilitychange` listener that aborts the request
 * when the tab is hidden and calls `create()` again when it returns --
 * re-POSTing the whole question, paying for the answer twice, and appending
 * the second stream's tokens onto the first. Keeping the connection open in
 * a hidden tab is both cheaper and the only behaviour consistent with the
 * paragraph above. */
export async function streamAnswer(
  request: QueryRequest,
  { onToken, onDone, onError, onAborted, signal }: StreamAnswerHandlers,
): Promise<void> {
  // A direct listener on the signal, not just a post-hoc `signal.aborted`
  // check in `catch`: `fetchEventSource` resolves cleanly rather than
  // throwing when the signal is already aborted before a connection is even
  // established, so relying only on its promise rejecting would leave the
  // caller with no signal at all in that case -- the message would stay
  // "streaming" forever with no way to tell it was actually stopped.
  let aborted = false;
  function markAborted() {
    aborted = true;
    onAborted?.();
  }
  signal?.addEventListener("abort", markAborted, { once: true });

  try {
    await fetchEventSource(apiUrl("/v1/query?stream=true"), {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(),
      },
      body: JSON.stringify({ ...request, stream: true }),
      signal,
      openWhenHidden: true,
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
    if (aborted || signal?.aborted) {
      return;
    }
    onError(error instanceof Error ? error.message : "The connection was interrupted.");
  } finally {
    signal?.removeEventListener("abort", markAborted);
  }
}
