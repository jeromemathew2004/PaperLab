"use client";

import { useState } from "react";
import { ChatCircleDots } from "@phosphor-icons/react";
import { useChat, type ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { CompareJobWatcher } from "./compare-job-watcher";
import { Composer } from "./composer";
import { MessageThread } from "./message-thread";
import { ReadingPanel } from "./reading-panel";
import { ReviewJobWatcher } from "./review-job-watcher";
import { SourcePanel } from "./source-panel";

export function ChatPanel() {
  const {
    messages,
    send,
    requestReview,
    pendingReviews,
    settleReview,
    requestComparison,
    pendingCompares,
    settleCompare,
    isStreaming,
  } = useChat();
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [expandedMessage, setExpandedMessage] = useState<ChatMessage | null>(null);
  const isEmpty = messages.length === 0;

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      {pendingReviews.map(({ jobId, assistantId }) => (
        <ReviewJobWatcher key={jobId} jobId={jobId} assistantId={assistantId} onSettled={settleReview} />
      ))}
      {pendingCompares.map(({ jobId, assistantId }) => (
        <CompareJobWatcher key={jobId} jobId={jobId} assistantId={assistantId} onSettled={settleCompare} />
      ))}

      {isEmpty ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-8 px-6">
          <div className="flex flex-col items-center gap-2 text-center">
            <ChatCircleDots size={28} weight="light" className="text-mist" />
            <h1 className="text-xl font-semibold text-ink">Ask a question about your papers</h1>
            <p className="max-w-xs text-sm text-mist">
              Drag a PDF into the chat, or click &ldquo;+&rdquo;, then ask a question about it here.
            </p>
          </div>
          <div className="w-full max-w-2xl">
            <Composer
              onSend={send}
              onRequestReview={requestReview}
              onRequestCompare={requestComparison}
              disabled={isStreaming}
              standalone
            />
          </div>
        </div>
      ) : (
        <>
          <MessageThread
            messages={messages}
            onSelectCitation={setSelectedCitation}
            onExpand={setExpandedMessage}
          />
          <Composer
            onSend={send}
            onRequestReview={requestReview}
            onRequestCompare={requestComparison}
            disabled={isStreaming}
          />
        </>
      )}

      <SourcePanel
        citation={selectedCitation}
        onOpenChange={(open) => !open && setSelectedCitation(null)}
      />
      <ReadingPanel
        message={expandedMessage}
        onOpenChange={(open) => !open && setExpandedMessage(null)}
        onSelectCitation={setSelectedCitation}
      />
    </div>
  );
}
