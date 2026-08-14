"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { requestComparison as postComparison } from "@/lib/api/compare";
import { requestLiteratureReview } from "@/lib/api/review";
import { streamAnswer } from "@/lib/api/query";
import type {
  Citation,
  ComparisonPayload,
  LiteratureReviewPayload,
  QueryRequest,
  RetrievedChunk,
  TraceEvent,
} from "@/lib/types";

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
  /** The question this assistant message answers, kept so a failed or
   * stopped answer can be re-run without the user retyping it. */
  question?: string;
  /** Whether the answer cited anything at all -- the backend's cheap,
   * deterministic grounding precondition, not a quality score. */
  grounded?: boolean;
  /** Which registered strategy answered: `linear` or `agentic`. */
  pipeline?: string;
  /** Provenance of the run: provider, model, prompt version, and for an
   * agentic run its plan. */
  runMetadata?: Record<string, string>;
  /** Everything retrieval returned, with scores, and the subset that
   * actually reached the prompt. Resolves `include_chunks: true`. */
  retrievedChunks?: RetrievedChunk[];
  promptChunks?: RetrievedChunk[];
  /** Present only once a literature-review-type assistant message
   * completes -- the full structured document behind its summary. */
  review?: LiteratureReviewPayload;
  /** Present only once a comparison-type assistant message completes. */
  compare?: ComparisonPayload;
  /** Every step an agentic run took, resolving `include_trace: true`.
   * Empty for the linear pipeline -- see `core/trace.py`. */
  trace?: TraceEvent[];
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

  const patchMessage = useCallback((id: string, patch: Partial<ChatMessage>) => {
    setMessages((prev) =>
      prev.map((message) => (message.id === id ? { ...message, ...patch } : message)),
    );
  }, []);

  /** Streams one question into an assistant message that already exists.
   * Shared by `send` (which creates the pair first) and `retry` (which
   * re-runs an existing one in place), so a retried question takes exactly
   * the same path as the original rather than a parallel one that can drift. */
  const runQuestion = useCallback(
    (assistantId: string, question: string, request: Omit<QueryRequest, "question"> = {}) => {
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;

      void streamAnswer(
        { ...request, question, include_trace: true, include_chunks: true },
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
            patchMessage(assistantId, {
              text: response.answer,
              citations: response.citations,
              trace: response.trace,
              grounded: response.grounded,
              pipeline: response.pipeline,
              runMetadata: response.metadata,
              retrievedChunks: response.retrieved_chunks,
              promptChunks: response.prompt_chunks,
              status: "done",
            });
          },
          onError: (message) => {
            patchMessage(assistantId, { status: "error", error: message });
          },
          onAborted: () => {
            // A deliberate stop, not a failure -- keep whatever text streamed
            // in so far rather than discarding it, and mark the message done
            // rather than errored.
            patchMessage(assistantId, { status: "done" });
          },
        },
      );
    },
    [patchMessage],
  );

  const send = useCallback(
    (question: string, request: Omit<QueryRequest, "question"> = {}) => {
      const trimmed = question.trim();
      if (!trimmed) return;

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
        {
          id: assistantId,
          role: "assistant",
          kind: "answer",
          text: "",
          citations: [],
          status: "streaming",
          question: trimmed,
        },
      ]);

      runQuestion(assistantId, trimmed, request);
    },
    [runQuestion],
  );

  /** Re-runs a question whose answer failed, replacing the failed message
   * rather than appending a second copy of the same exchange. The question
   * is passed in rather than looked up, so this stays referentially stable
   * across renders and does not defeat the memoized message rows. */
  const retry = useCallback(
    (assistantId: string, question: string) => {
      patchMessage(assistantId, {
        text: "",
        citations: [],
        status: "streaming",
        error: undefined,
      });
      runQuestion(assistantId, question);
    },
    [patchMessage, runQuestion],
  );

  const requestReview = useCallback(
    (topic: string, maxPapers?: number) => {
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
        {
          id: assistantId,
          role: "assistant",
          kind: "review",
          text: "",
          citations: [],
          status: "streaming",
        },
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
    },
    [patchMessage],
  );

  const settleReview = useCallback(
    (
      jobId: string,
      assistantId: string,
      result:
        | { succeeded: true; payload: LiteratureReviewPayload }
        | { succeeded: false; error: string },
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
    [patchMessage],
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
        {
          id: crypto.randomUUID(),
          role: "user",
          kind: "compare",
          text: label,
          citations: [],
          status: "done",
        },
        {
          id: assistantId,
          role: "assistant",
          kind: "compare",
          text: "",
          citations: [],
          status: "streaming",
        },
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
    [patchMessage],
  );

  const settleCompare = useCallback(
    (
      jobId: string,
      assistantId: string,
      result:
        | { succeeded: true; payload: ComparisonPayload }
        | { succeeded: false; error: string },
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
    [patchMessage],
  );

  const cancel = useCallback(() => {
    controllerRef.current?.abort();
  }, []);

  useEffect(() => () => controllerRef.current?.abort(), []);

  return {
    messages,
    send,
    retry,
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
