"use client";

import { memo } from "react";
import { motion } from "motion/react";
import {
  ArrowClockwise,
  ArrowsOutSimple,
  MagnifyingGlass,
  Scales,
  Stack,
  TreeStructure,
  WarningCircle,
} from "@phosphor-icons/react";
import type { ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { AnswerProvenance } from "./answer-provenance";
import { AnswerSources } from "./answer-sources";
import { MessageText } from "./message-text";

const DOT_DELAYS = [0, 0.15, 0.3];

function TypingIndicator({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-2 px-1 py-2" role="status">
      <div aria-hidden className="flex items-center gap-1">
        {DOT_DELAYS.map((delay) => (
          <motion.span
            key={delay}
            className="size-1.5 rounded-full bg-mist"
            animate={{ opacity: [0.3, 1, 0.3] }}
            transition={{ duration: 1.2, repeat: Infinity, ease: [0.16, 1, 0.3, 1], delay }}
          />
        ))}
      </div>
      <span className="text-xs text-mist">{label}</span>
    </div>
  );
}

/** A secondary action under an answer. `text-mist` at full opacity rather
 * than `opacity-50`: a 50%-opacity mist on paper lands near 2.5:1 against
 * the background, which fails WCAG AA for text at any size, and "only
 * legible once you hover the right element" is not a discoverable control. */
function MessageAction({
  icon: Icon,
  label,
  onClick,
}: {
  icon: typeof ArrowsOutSimple;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1 rounded text-xs text-mist transition-colors hover:text-ink focus-visible:ring-2 focus-visible:ring-verified focus-visible:ring-offset-2 focus-visible:ring-offset-background focus-visible:outline-none"
    >
      <Icon size={12} weight="regular" />
      {label}
    </button>
  );
}

function AssistantMessageImpl({
  message,
  onSelectCitation,
  onExpand,
  onViewTrace,
  onViewEvidence,
  onRetry,
}: {
  message: ChatMessage;
  onSelectCitation: (citation: Citation) => void;
  onExpand: (message: ChatMessage) => void;
  onViewTrace: (message: ChatMessage) => void;
  onViewEvidence: (message: ChatMessage) => void;
  onRetry: (assistantId: string, question: string) => void;
}) {
  if (message.status === "error") {
    return (
      <div
        role="alert"
        className="flex items-start gap-2 rounded-xl border border-flag/30 bg-flag/5 px-4 py-3"
      >
        <WarningCircle size={16} weight="regular" className="mt-0.5 shrink-0 text-flag" />
        <div className="min-w-0 flex-1">
          <p className="text-sm leading-relaxed text-flag">{message.error}</p>
          {message.question && (
            <button
              type="button"
              onClick={() => onRetry(message.id, message.question as string)}
              className="mt-2 inline-flex items-center gap-1 rounded text-xs font-medium text-flag underline underline-offset-2 focus-visible:ring-2 focus-visible:ring-flag focus-visible:outline-none"
            >
              <ArrowClockwise size={12} weight="bold" />
              Ask again
            </button>
          )}
        </div>
      </div>
    );
  }

  if (message.status === "streaming" && message.text.length === 0) {
    const label =
      message.kind === "review"
        ? "Researching across your papers…"
        : message.kind === "compare"
          ? "Comparing papers…"
          : "Retrieving passages…";
    return <TypingIndicator label={label} />;
  }

  const isDone = message.status === "done";
  const hasEvidence = (message.retrievedChunks?.length ?? 0) > 0;

  return (
    <div className="max-w-full">
      {message.review && (
        <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-verified-ink">
          <Stack size={12} weight="bold" />
          Literature review
          {message.review.partial && (
            <span className="text-mist">· partial, some papers were skipped</span>
          )}
        </div>
      )}
      {message.compare && (
        <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-verified-ink">
          <Scales size={12} weight="bold" />
          Paper comparison
          {message.compare.partial && (
            <span className="text-mist">· partial, some papers were skipped</span>
          )}
        </div>
      )}

      <div
        aria-live={message.status === "streaming" ? "polite" : "off"}
        aria-busy={message.status === "streaming"}
      >
        <MessageText
          text={message.text}
          citations={message.citations}
          onSelectCitation={onSelectCitation}
        />
      </div>

      {isDone && <AnswerProvenance message={message} />}

      {isDone && message.citations.length > 0 && (
        <AnswerSources citations={message.citations} onSelectCitation={onSelectCitation} />
      )}

      {isDone && (
        <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5">
          <MessageAction
            icon={ArrowsOutSimple}
            label={
              message.review
                ? "Open full review"
                : message.compare
                  ? "Open full comparison"
                  : "Open in panel"
            }
            onClick={() => onExpand(message)}
          />
          {hasEvidence && (
            <MessageAction
              icon={MagnifyingGlass}
              label={`Evidence (${message.retrievedChunks?.length})`}
              onClick={() => onViewEvidence(message)}
            />
          )}
          {message.trace && message.trace.length > 0 && (
            <MessageAction
              icon={TreeStructure}
              label="Agent trace"
              onClick={() => onViewTrace(message)}
            />
          )}
        </div>
      )}
    </div>
  );
}

/** Memoized on the message identity. Every streamed token replaces one
 * message object in the thread array, so without this the whole transcript
 * re-renders -- including the citation-marker scan in `MessageText` for
 * every completed answer above -- on each of hundreds of tokens. */
export const AssistantMessage = memo(AssistantMessageImpl);
