"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { streamAnswer } from "@/lib/api/query";
import type { QueryRequest, QueryResponse } from "@/lib/types";

interface AskState {
  status: "idle" | "streaming" | "done" | "error";
  answer: string;
  response: QueryResponse | null;
  error: string | null;
}

const INITIAL_STATE: AskState = { status: "idle", answer: "", response: null, error: null };

/** Drives one streamed question through `POST /v1/query?stream=true`.
 * `answer` accumulates as `token` events arrive; `response` (citations
 * included) is only set once the `done` event lands. Calling `ask` again
 * cancels any question still in flight. */
export function useAskQuestion() {
  const [state, setState] = useState<AskState>(INITIAL_STATE);
  const controllerRef = useRef<AbortController | null>(null);

  const ask = useCallback((request: QueryRequest) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setState({ status: "streaming", answer: "", response: null, error: null });

    void streamAnswer(request, {
      signal: controller.signal,
      onToken: (text) => {
        setState((prev) => ({ ...prev, answer: prev.answer + text }));
      },
      onDone: (response) => {
        setState({ status: "done", answer: response.answer, response, error: null });
      },
      onError: (message) => {
        setState((prev) => ({ ...prev, status: "error", error: message }));
      },
    });
  }, []);

  const cancel = useCallback(() => {
    controllerRef.current?.abort();
  }, []);

  const reset = useCallback(() => setState(INITIAL_STATE), []);

  // Cancel an in-flight question if the component unmounts (e.g. the user
  // navigates away mid-answer) rather than let it keep streaming unheard.
  useEffect(() => () => controllerRef.current?.abort(), []);

  return { ...state, ask, cancel, reset };
}
