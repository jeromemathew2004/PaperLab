"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { requestComparison as postComparison } from "@/lib/api/compare";
import { requestLiteratureReview } from "@/lib/api/review";
import { streamAnswer } from "@/lib/api/query";
import type { Citation, ComparisonPayload, LiteratureReviewPayload, QueryRequest } from "@/lib/types";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  /** What kind of request this assistant message is answering -- lets the
   * loading state say "Researching…"/"Comparing…" instead of a generic
   * typing indicator, since both take minutes, not seconds. */
  kind: "answer" | "review" | "compare";
  text: string;
  citations: Citation[];
  status: "streaming" | "done" | "error";
  error?: string;
  /** Present only once a literature-review-type assistant message
   * completes -- the full structured document behind its summary. */
  review?: LiteratureReviewPayload;
  /** Present only once a comparison-type assistant message completes. */
  compare?: ComparisonPayload;
}

export interface PendingReviewJob {
  jobId: string;
  assistantId: string;
}

export interface PendingCompareJob {
  jobId: string;
  assistantId: string;
}

/** Drives a client-side chat thread over `POST /v1/query?stream=true`, plus
 * literature reviews (`POST /v1/literature-review`) and paper comparisons
 * (`POST /v1/compare`). The backend has no conversation entity -- each
 * question is answered fresh against the whole corpus -- so the thread
 * itself only ever lives here, lost on refresh like the placeholder it
 * replaces always implied.
 *
 * A review or comparison is job-based (minutes, not seconds), so neither can
 * stream inline the way an answer does. `pendingReviews`/`pendingCompares`
 * name the jobs in flight; the caller renders one `ReviewJobWatcher` /
 * `CompareJobWatcher` per entry (the same poll-and-report pattern `UploadRow`
 * uses for uploads) and calls `settleReview`/`settleCompare` when a job
 * resolves, since only a component can call the polling hook. */
export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingReviews, setPendingReviews] = useState<PendingReviewJob[]>([]);
  const [pendingCompares, setPendingCompares] = useState<PendingCompareJob[]>([]);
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

  const requestComparison = useCallback(
    (papers: { id: string; title: string | null }[], focus?: string) => {
      if (papers.length < 2) return;
      const trimmedFocus = focus?.trim() || undefined;
      const titles = papers.map((paper) => paper.title ?? "Untitled paper").join(", ");
      const label = trimmedFocus ? `Compare: ${titles} — on ${trimmedFocus}` : `Compare: ${titles}`;

      const assistantId = crypto.randomUUID();
      setMessages((prev) => [
        ...prev,
        { id: crypto.randomUUID(), role: "user", kind: "compare", text: label, citations: [], status: "done" },
        { id: assistantId, role: "assistant", kind: "compare", text: "", citations: [], status: "streaming" },
      ]);

      postComparison({ paper_ids: papers.map((paper) => paper.id), focus: trimmedFocus })
        .then((job) => {
          setPendingCompares((prev) => [...prev, { jobId: job.id, assistantId }]);
        })
        .catch((error) => {
          patchMessage(assistantId, {
            status: "error",
            error: error instanceof Error ? error.message : "Could not start the comparison.",
          });
        });
    },
    [],
  );

  const settleCompare = useCallback(
    (
      jobId: string,
      assistantId: string,
      result: { succeeded: true; payload: ComparisonPayload } | { succeeded: false; error: string },
    ) => {
      setPendingCompares((prev) => prev.filter((job) => job.jobId !== jobId));
      if (result.succeeded) {
        patchMessage(assistantId, {
          status: "done",
          text: result.payload.overview,
          citations: result.payload.citations,
          compare: result.payload,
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

  return {
    messages,
    send,
    requestReview,
    pendingReviews,
    settleReview,
    requestComparison,
    pendingCompares,
    settleCompare,
    cancel,
    isStreaming,
  };
}
