"use client";

import { useEffect, useRef } from "react";
import type { ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { AssistantMessage } from "./assistant-message";
import { UserMessage } from "./user-message";

export function MessageThread({
  messages,
  onSelectCitation,
  onExpand,
}: {
  messages: ChatMessage[];
  onSelectCitation: (citation: Citation) => void;
  onExpand: (message: ChatMessage) => void;
}) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  return (
    <div className="flex-1 overflow-y-auto px-6 py-6">
      <div className="mx-auto flex max-w-2xl flex-col gap-4">
        {messages.map((message) =>
          message.role === "user" ? (
            <UserMessage key={message.id} text={message.text} />
          ) : (
            <AssistantMessage
              key={message.id}
              message={message}
              onSelectCitation={onSelectCitation}
              onExpand={onExpand}
            />
          ),
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
