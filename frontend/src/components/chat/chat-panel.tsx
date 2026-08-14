"use client";

import { useState } from "react";
import { useChat, type ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { CompareJobWatcher } from "./compare-job-watcher";
import { Composer } from "./composer";
import { EmptyState } from "./empty-state";
import { EvidencePanel } from "./evidence-panel";
import { MessageThread } from "./message-thread";
import { ReadingPanel } from "./reading-panel";
import { ReviewJobWatcher } from "./review-job-watcher";
import { SourcePanel } from "./source-panel";
import { TracePanel } from "./trace-panel";

export function ChatPanel() {
  const {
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
  } = useChat();
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [expandedMessage, setExpandedMessage] = useState<ChatMessage | null>(null);
  const [tracedMessage, setTracedMessage] = useState<ChatMessage | null>(null);
  const [evidenceMessage, setEvidenceMessage] = useState<ChatMessage | null>(null);
  const isEmpty = messages.length === 0;
  const lastMessage = messages.at(-1);
  // Only a streaming *answer* is abortable this way -- a review or comparison
  // is a background job with no cancel endpoint, so `cancel()` (aborting the
  // question fetch) would do nothing for those, and offering a stop button
  // that silently doesn't work would be worse than no button at all.
  const isGeneratingAnswer = lastMessage?.status === "streaming" && lastMessage.kind === "answer";

  const composer = (
    <Composer
      onSend={send}
      onRequestReview={requestReview}
      onRequestCompare={requestComparison}
      disabled={isStreaming}
      isGenerating={isGeneratingAnswer}
      onStop={cancel}
      standalone={isEmpty}
    />
  );

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      {pendingReviews.map(({ jobId, assistantId }) => (
        <ReviewJobWatcher
          key={jobId}
          jobId={jobId}
          assistantId={assistantId}
          onSettled={settleReview}
        />
      ))}
      {pendingCompares.map(({ jobId, assistantId }) => (
        <CompareJobWatcher
          key={jobId}
          jobId={jobId}
          assistantId={assistantId}
          onSettled={settleCompare}
        />
      ))}

      {isEmpty ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-8 overflow-y-auto px-4 py-8 sm:px-6">
          <EmptyState onAsk={send} />
          <div className="w-full max-w-2xl">{composer}</div>
        </div>
      ) : (
        <>
          <MessageThread
            messages={messages}
            onSelectCitation={setSelectedCitation}
            onExpand={setExpandedMessage}
            onViewTrace={setTracedMessage}
            onViewEvidence={setEvidenceMessage}
            onRetry={retry}
          />
          {composer}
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
      <TracePanel message={tracedMessage} onOpenChange={(open) => !open && setTracedMessage(null)} />
      <EvidencePanel
        message={evidenceMessage}
        onOpenChange={(open) => !open && setEvidenceMessage(null)}
      />
    </div>
  );
}
