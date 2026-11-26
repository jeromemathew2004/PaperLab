"use client";

import { useState } from "react";
import { ChatCircleDots } from "@phosphor-icons/react";
import { useChat, type ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { Composer } from "./composer";
import { MessageThread } from "./message-thread";
import { ReadingPanel } from "./reading-panel";
import { SourcePanel } from "./source-panel";

export function ChatPanel() {
  const { messages, send, isStreaming } = useChat();
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [expandedMessage, setExpandedMessage] = useState<ChatMessage | null>(null);
  const isEmpty = messages.length === 0;

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      {isEmpty ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-8 px-6">
          <div className="flex flex-col items-center gap-2 text-center">
            <ChatCircleDots size={28} weight="light" className="text-mist" />
            <h1 className="text-xl font-semibold text-ink">Ask a question about your papers</h1>
            <p className="max-w-xs text-sm text-mist">
              Upload a paper on by dragging and dropping in the chat   or click on '+', then ask a question about it here.
            </p>
          </div>
          <div className="w-full max-w-2xl">
            <Composer onSend={send} disabled={isStreaming} standalone />
          </div>
        </div>
      ) : (
        <>
          <MessageThread
            messages={messages}
            onSelectCitation={setSelectedCitation}
            onExpand={setExpandedMessage}
          />
          <Composer onSend={send} disabled={isStreaming} />
        </>
      )}

      <SourcePanel
        citation={selectedCitation}
        onOpenChange={(open) => !open && setSelectedCitation(null)}
      />
      <ReadingPanel
        title="Answer"
        text={expandedMessage?.text ?? null}
        citations={expandedMessage?.citations ?? []}
        onOpenChange={(open) => !open && setExpandedMessage(null)}
        onSelectCitation={setSelectedCitation}
      />
    </div>
  );
}
