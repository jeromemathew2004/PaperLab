"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { requestLiteratureReview } from "@/lib/api/review";
import { streamAnswer } from "@/lib/api/query";
import type { Citation, LiteratureReviewPayload, QueryRequest } from "@/lib/types";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  /** What kind of request this assistant message is answering -- lets the
   * loading state say "Researching…" for a review instead of a generic
   * typing indicator, since a review takes minutes, not seconds. */
  kind: "answer" | "review";
  text: string;
  citations: Citation[];
  status: "streaming" | "done" | "error";
  error?: string;
  /** Present only once a literature-review-type assistant message
   * completes -- the full structured document behind its summary. */
  review?: LiteratureReviewPayload;
}

export interface PendingReviewJob {
  jobId: string;
  assistantId: string;
}

/** Drives a client-side chat thread over `POST /v1/query?stream=true`, plus
 * literature reviews over `POST /v1/literature-review`. The backend has no
 * conversation entity -- each question is answered fresh against the whole
 * corpus -- so the thread itself only ever lives here, lost on refresh like
 * the placeholder it replaces always implied.
 *
 * A review is job-based (minutes, not seconds), so it can't stream inline
 * the way an answer does. `pendingReviews` names the jobs in flight; the
 * caller renders one `ReviewJobWatcher` per entry (the same poll-and-report
 * pattern `UploadRow` uses for uploads) and calls `settleReview` when a job
 * resolves, since only a component can call the polling hook. */
export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingReviews, setPendingReviews] = useState<PendingReviewJob[]>([]);
  const controllerRef = useRef<AbortController | null>(null);

  const isStreaming = messages.at(-1)?.status === "streaming";

  function patchMessage(id: string, patch: Partial<ChatMessage>) {
    setMessages((prev) => prev.map((message) => (message.id === id ? { ...message, ...patch } : message)));
  }

  const send = useCallback(
    (question: string, request: Omit<QueryRequest, "question"> = {}) => {
      const trimmed = question.trim();
      if (!trimmed) return;

      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;

      const assistantId = crypto.randomUUID();
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "user",
          kind: "answer",
          text: trimmed,
          citations: [],
          status: "done",
        },
        { id: assistantId, role: "assistant", kind: "answer", text: "", citations: [], status: "streaming" },
      ]);

      void streamAnswer(
        { ...request, question: trimmed },
        {
          signal: controller.signal,
          onToken: (text) => {
            setMessages((prev) =>
              prev.map((message) =>
                message.id === assistantId ? { ...message, text: message.text + text } : message,
              ),
            );
          },
          onDone: (response) => {
            patchMessage(assistantId, { text: response.answer, citations: response.citations, status: "done" });
          },
          onError: (message) => {
            patchMessage(assistantId, { status: "error", error: message });
          },
        },
      );
    },
    [],
  );

  const requestReview = useCallback((topic: string, maxPapers?: number) => {
    const trimmed = topic.trim();
    if (!trimmed) return;

    const assistantId = crypto.randomUUID();
    setMessages((prev) => [
      ...prev,
      {
        id: crypto.randomUUID(),
        role: "user",
        kind: "review",
        text: `Literature review: ${trimmed}`,
        citations: [],
        status: "done",
      },
      { id: assistantId, role: "assistant", kind: "review", text: "", citations: [], status: "streaming" },
    ]);

    requestLiteratureReview({ topic: trimmed, max_papers: maxPapers })
      .then((job) => {
        setPendingReviews((prev) => [...prev, { jobId: job.id, assistantId }]);
      })
      .catch((error) => {
        patchMessage(assistantId, {
          status: "error",
          error: error instanceof Error ? error.message : "Could not start the review.",
        });
      });
  }, []);

  const settleReview = useCallback(
    (
      jobId: string,
      assistantId: string,
      result: { succeeded: true; payload: LiteratureReviewPayload } | { succeeded: false; error: string },
    ) => {
      setPendingReviews((prev) => prev.filter((job) => job.jobId !== jobId));
      if (result.succeeded) {
        patchMessage(assistantId, {
          status: "done",
          text: result.payload.summary,
          citations: result.payload.citations,
          review: result.payload,
        });
      } else {
        patchMessage(assistantId, { status: "error", error: result.error });
      }
    },
    [],
  );

  const cancel = useCallback(() => {
    controllerRef.current?.abort();
  }, []);

  useEffect(() => () => controllerRef.current?.abort(), []);

  return { messages, send, requestReview, pendingReviews, settleReview, cancel, isStreaming };
}
