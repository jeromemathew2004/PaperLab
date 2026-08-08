"use client";

import type { ReactNode } from "react";
import type { Citation } from "@/lib/types";
import { CitationChip } from "./citation-chip";

/** Mirrors `core/generation/citations.py`'s `CITATION_PATTERN` exactly:
 * a bracketed 1-3 digit number, half-width or full-width brackets. */
const MARKER_PATTERN = /[[［【](\d{1,3})[\]］】]/g;

/** Splits answer text on citation markers, rendering each as a clickable
 * chip when it resolves against a real citation. A marker that shows up
 * before `citations` has populated (mid-stream -- citations only arrive
 * with the `done` event) renders as plain bracketed text until the
 * response completes and the chip appears in its place. */
export function MessageText({
  text,
  citations,
  onSelectCitation,
}: {
  text: string;
  citations: Citation[];
  onSelectCitation: (citation: Citation) => void;
}) {
  const citationsByMarker = new Map(citations.map((citation) => [citation.marker, citation]));
  const parts: ReactNode[] = [];
  let lastIndex = 0;

  for (const match of text.matchAll(MARKER_PATTERN)) {
    const index = match.index ?? 0;
    if (index > lastIndex) parts.push(text.slice(lastIndex, index));

    const citation = citationsByMarker.get(Number(match[1]));
    parts.push(
      citation ? (
        <CitationChip key={`${citation.marker}-${index}`} citation={citation} onSelect={onSelectCitation} />
      ) : (
        match[0]
      ),
    );
    lastIndex = index + match[0].length;
  }
  if (lastIndex < text.length) parts.push(text.slice(lastIndex));

  return <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-ink">{parts}</p>;
}
