"use client";

import { Fragment, memo, useMemo, type ReactNode } from "react";
import type { Citation } from "@/lib/types";
import { CitationChip } from "./citation-chip";

/** Mirrors `core/generation/citations.py`'s `CITATION_PATTERN` exactly:
 * a bracketed 1-3 digit number, half-width or full-width brackets. */
const MARKER_PATTERN = /[[［【](\d{1,3})[\]］】]/g;

/** A leading `-`, `*` or `1.` on its own line. Answers over a corpus of
 * papers routinely come back as lists ("three methods are compared: ..."),
 * and a list rendered as one pre-wrapped blob is the difference between
 * scannable and not. */
const BULLET_PATTERN = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** Splits one run of text on citation markers, rendering each as a clickable
 * chip when it resolves against a real citation. A marker that shows up
 * before `citations` has populated (mid-stream -- citations only arrive with
 * the `done` event) renders as plain bracketed text until the response
 * completes and the chip appears in its place. */
function renderWithCitations(
  text: string,
  citationsByMarker: Map<number, Citation>,
  onSelectCitation: (citation: Citation) => void,
  keyPrefix: string,
): ReactNode[] {
  const parts: ReactNode[] = [];
  let lastIndex = 0;

  for (const match of text.matchAll(MARKER_PATTERN)) {
    const index = match.index ?? 0;
    if (index > lastIndex) parts.push(text.slice(lastIndex, index));

    const citation = citationsByMarker.get(Number(match[1]));
    parts.push(
      citation ? (
        <CitationChip
          key={`${keyPrefix}-${citation.marker}-${index}`}
          citation={citation}
          onSelect={onSelectCitation}
        />
      ) : (
        <Fragment key={`${keyPrefix}-raw-${index}`}>{match[0]}</Fragment>
      ),
    );
    lastIndex = index + match[0].length;
  }
  if (lastIndex < text.length) parts.push(text.slice(lastIndex));

  return parts;
}

interface Block {
  kind: "paragraph" | "list";
  lines: string[];
}

/** Groups raw answer text into paragraphs and bullet runs. Deliberately not
 * a Markdown renderer: the generation prompts do not promise Markdown, and
 * pulling in a parser to interpret stray asterisks in a quoted passage as
 * emphasis would corrupt exactly the research text this product exists to
 * reproduce faithfully. Blank-line paragraphs and leading bullets are the
 * two structures the model reliably does produce. */
function toBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const chunk of text.split(/\n{2,}/)) {
    if (!chunk.trim()) continue;
    // A blank line always ends the previous block, so a new paragraph is
    // never appended to the one before it.
    const startOfChunk = blocks.length;
    for (const line of chunk.split("\n")) {
      if (!line.trim()) continue;
      const kind: Block["kind"] = BULLET_PATTERN.test(line) ? "list" : "paragraph";
      const open = blocks.length > startOfChunk ? blocks[blocks.length - 1] : undefined;
      // Consecutive lines of the same kind belong together: bullets as one
      // list, and soft-wrapped prose as one paragraph rather than a stack of
      // one-line paragraphs with gaps between them.
      if (open && open.kind === kind) open.lines.push(line);
      else blocks.push({ kind, lines: [line] });
    }
  }
  return blocks;
}

function MessageTextImpl({
  text,
  citations,
  onSelectCitation,
}: {
  text: string;
  citations: Citation[];
  onSelectCitation: (citation: Citation) => void;
}) {
  const citationsByMarker = useMemo(
    () => new Map(citations.map((citation) => [citation.marker, citation])),
    [citations],
  );
  const blocks = useMemo(() => toBlocks(text), [text]);

  return (
    <div className="flex flex-col gap-3 text-[15px] leading-relaxed text-ink">
      {blocks.map((block, blockIndex) =>
        block.kind === "list" ? (
          <ul key={blockIndex} className="flex list-disc flex-col gap-1.5 pl-5 marker:text-mist">
            {block.lines.map((line, lineIndex) => (
              <li key={lineIndex}>
                {renderWithCitations(
                  line.replace(BULLET_PATTERN, ""),
                  citationsByMarker,
                  onSelectCitation,
                  `${blockIndex}-${lineIndex}`,
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p key={blockIndex} className="whitespace-pre-wrap">
            {renderWithCitations(
              block.lines.join("\n"),
              citationsByMarker,
              onSelectCitation,
              String(blockIndex),
            )}
          </p>
        ),
      )}
    </div>
  );
}

export const MessageText = memo(MessageTextImpl);
