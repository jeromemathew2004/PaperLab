"use client";

import { motion } from "motion/react";
import { ArrowsOutSimple, Scales, Stack, WarningCircle } from "@phosphor-icons/react";
import type { ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { MessageText } from "./message-text";

const DOT_DELAYS = [0, 0.15, 0.3];

function TypingIndicator({ label }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 px-1 py-2" role="status" aria-label={label ?? "Thinking"}>
      <div className="flex items-center gap-1">
        {DOT_DELAYS.map((delay) => (
          <motion.span
            key={delay}
            className="size-1.5 rounded-full bg-mist"
            animate={{ opacity: [0.3, 1, 0.3] }}
            transition={{ duration: 1.2, repeat: Infinity, ease: [0.16, 1, 0.3, 1], delay }}
          />
        ))}
      </div>
      {label && <span className="text-xs text-mist">{label}</span>}
    </div>
  );
}

export function AssistantMessage({
  message,
  onSelectCitation,
  onExpand,
}: {
  message: ChatMessage;
  onSelectCitation: (citation: Citation) => void;
  onExpand: (message: ChatMessage) => void;
}) {
  if (message.status === "error") {
    return (
      <div className="flex items-start gap-2 rounded-xl border border-flag/30 bg-flag/5 px-4 py-3">
        <WarningCircle size={16} weight="regular" className="mt-0.5 shrink-0 text-flag" />
        <p className="text-sm leading-relaxed text-flag">{message.error}</p>
      </div>
    );
  }

  if (message.status === "streaming" && message.text.length === 0) {
    const label =
      message.kind === "review"
        ? "Researching across your papers…"
        : message.kind === "compare"
          ? "Comparing papers…"
          : undefined;
    return <TypingIndicator label={label} />;
  }

  return (
    <div className="group max-w-[85%]">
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
      <MessageText text={message.text} citations={message.citations} onSelectCitation={onSelectCitation} />
      {message.status === "done" && (
        <button
          type="button"
          onClick={() => onExpand(message)}
          aria-label={
            message.review
              ? "Open the full literature review"
              : message.compare
                ? "Open the full paper comparison"
                : "Open this answer in the reading panel"
          }
          className="mt-1.5 inline-flex items-center gap-1 text-xs text-mist opacity-50 transition-opacity hover:text-ink focus-visible:opacity-100 focus-visible:outline-none group-hover:opacity-100"
        >
          <ArrowsOutSimple size={12} weight="regular" />
          {message.review ? "Open full review" : message.compare ? "Open full comparison" : "Open in panel"}
        </button>
      )}
    </div>
  );
}
