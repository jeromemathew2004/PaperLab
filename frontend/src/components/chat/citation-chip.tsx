"use client";

import type { Citation } from "@/lib/types";

/** The same numbered-chip visual language as the landing page's
 * `CitationTrace` -- one signature, used everywhere it means the same
 * thing: this claim resolves to a specific passage. */
export function CitationChip({
  citation,
  onSelect,
}: {
  citation: Citation;
  onSelect: (citation: Citation) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onSelect(citation)}
      aria-label={`View source for citation ${citation.marker}`}
      className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-verified px-1 align-middle font-mono text-[11px] font-semibold text-primary-foreground transition-transform hover:scale-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-verified focus-visible:ring-offset-2 focus-visible:ring-offset-background"
    >
      {citation.marker}
    </button>
  );
}
