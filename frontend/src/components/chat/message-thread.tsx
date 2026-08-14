"use client";

import { useEffect, useRef } from "react";
import type { ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { AssistantMessage } from "./assistant-message";
import { UserMessage } from "./user-message";

/** How far from the bottom still counts as "following along". Generous
 * enough that a token arriving mid-scroll doesn't flip the mode. */
const PINNED_THRESHOLD_PX = 120;

export function MessageThread({
  messages,
  onSelectCitation,
  onExpand,
  onViewTrace,
  onViewEvidence,
  onRetry,
}: {
  messages: ChatMessage[];
  onSelectCitation: (citation: Citation) => void;
  onExpand: (message: ChatMessage) => void;
  onViewTrace: (message: ChatMessage) => void;
  onViewEvidence: (message: ChatMessage) => void;
  onRetry: (assistantId: string, question: string) => void;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const isPinnedRef = useRef(true);

  useEffect(() => {
    const element = scrollRef.current;
    if (!element || !isPinnedRef.current) return;
    // `auto`, not `smooth`: a streamed answer fires this on every token, and
    // a smooth scroll that never finishes before the next one starts leaves
    // the thread permanently mid-animation and lagging the text.
    element.scrollTo({ top: element.scrollHeight, behavior: "auto" });
  }, [messages]);

  function handleScroll() {
    const element = scrollRef.current;
    if (!element) return;
    // Scrolling up to re-read an earlier answer must not be undone by the
    // next token arriving. Auto-scroll resumes when the user returns to the
    // bottom themselves.
    isPinnedRef.current =
      element.scrollHeight - element.scrollTop - element.clientHeight < PINNED_THRESHOLD_PX;
  }

  return (
    <div
      ref={scrollRef}
      onScroll={handleScroll}
      className="flex-1 overflow-y-auto px-4 py-6 sm:px-6"
    >
      <ol className="mx-auto flex max-w-2xl list-none flex-col gap-5">
        {messages.map((message) => (
          <li key={message.id}>
            {message.role === "user" ? (
              <UserMessage text={message.text} />
            ) : (
              <AssistantMessage
                message={message}
                onSelectCitation={onSelectCitation}
                onExpand={onExpand}
                onViewTrace={onViewTrace}
                onViewEvidence={onViewEvidence}
                onRetry={onRetry}
              />
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
