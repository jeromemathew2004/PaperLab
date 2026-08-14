"use client";

import type { PaperStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

/** One vocabulary for indexing state, shared by the sidebar row and the
 * detail panel. Colour is never the only signal -- each state carries a
 * word too, since a coloured dot alone is unreadable to anyone who cannot
 * distinguish the hues, and "grey pulsing" versus "solid blue" is not a
 * distinction worth betting a workflow on. */
const STATUS: Record<PaperStatus, { label: string; dot: string; text: string; help: string }> = {
  processing: {
    label: "Indexing",
    dot: "bg-mist/60 animate-pulse",
    text: "text-mist",
    help: "Being parsed, chunked and embedded. Not searchable yet.",
  },
  ready: {
    label: "Indexed",
    dot: "bg-verified",
    text: "text-verified-ink",
    help: "Searchable and citable.",
  },
  failed: {
    label: "Failed",
    dot: "bg-flag",
    text: "text-flag",
    help: "Indexing did not finish. Reindex to try again.",
  },
};

export function PaperStatusDot({ status }: { status: PaperStatus }) {
  return (
    <span
      role="img"
      aria-label={STATUS[status].label}
      title={STATUS[status].help}
      className={cn("size-1.5 shrink-0 rounded-full", STATUS[status].dot)}
    />
  );
}

export function PaperStatusBadge({ status }: { status: PaperStatus }) {
  const meta = STATUS[status];
  return (
    <span
      title={meta.help}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border border-line px-2 py-0.5 text-xs font-medium",
        meta.text,
      )}
    >
      <span aria-hidden className={cn("size-1.5 rounded-full", meta.dot)} />
      {meta.label}
    </span>
  );
}

export function paperStatusLabel(status: PaperStatus): string {
  return STATUS[status].label;
}
