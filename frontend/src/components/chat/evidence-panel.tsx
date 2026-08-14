"use client";

import { useMemo } from "react";
import { MagnifyingGlass } from "@phosphor-icons/react";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { usePaperByChecksum } from "@/hooks/use-papers";
import type { ChatMessage } from "@/hooks/use-chat";
import { sectionLabel, shortChecksum } from "@/lib/format";
import type { RetrievedChunk } from "@/lib/types";
import { cn } from "@/lib/utils";

interface RankedPassage extends RetrievedChunk {
  rank: number;
  reachedPrompt: boolean;
}

/** Every passage retrieval returned for a question, in rank order, marked
 * with whether it survived reranking into the prompt.
 *
 * This is the part of a RAG system that is normally invisible and is the
 * first thing worth seeing when an answer looks wrong: a question that
 * retrieved nothing relevant failed at retrieval, and a question that
 * retrieved the right passage and answered badly failed at generation. The
 * two have completely different fixes, and only this view distinguishes
 * them. Scores are shown raw -- they are strategy-dependent (cosine
 * similarity, BM25, or an RRF fusion score), so the ordering is the
 * meaningful part, not the absolute value. */
export function EvidencePanel({
  message,
  onOpenChange,
}: {
  message: ChatMessage | null;
  onOpenChange: (open: boolean) => void;
}) {
  const paperFor = usePaperByChecksum();

  const passages = useMemo<RankedPassage[]>(() => {
    const retrieved = message?.retrievedChunks ?? [];
    const promptIds = new Set((message?.promptChunks ?? []).map((chunk) => chunk.chunk_id));
    return retrieved.map((chunk, index) => ({
      ...chunk,
      rank: index + 1,
      reachedPrompt: promptIds.has(chunk.chunk_id),
    }));
  }, [message]);

  const usedCount = passages.filter((passage) => passage.reachedPrompt).length;

  return (
    <Sheet open={message !== null} onOpenChange={onOpenChange}>
      <SheetContent className="w-full sm:max-w-xl">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <MagnifyingGlass size={16} weight="regular" className="text-mist" />
            Retrieved evidence
          </SheetTitle>
          <SheetDescription>
            {passages.length} passage{passages.length === 1 ? "" : "s"} retrieved, {usedCount}{" "}
            reached the prompt.
          </SheetDescription>
        </SheetHeader>

        <div className="flex min-h-0 flex-col gap-2 overflow-y-auto px-4 pb-6">
          {passages.length === 0 ? (
            <p className="rounded-lg border border-dashed border-line px-4 py-8 text-center text-sm text-mist">
              Retrieval returned nothing for this question. Either the corpus has no passage on
              the topic, or the question needs rewording.
            </p>
          ) : (
            passages.map((passage) => {
              const paper = paperFor(passage.document_checksum);
              return (
                <article
                  key={`${passage.chunk_id}-${passage.rank}`}
                  className={cn(
                    "rounded-lg border p-3",
                    passage.reachedPrompt
                      ? "border-verified/35 bg-verified/5"
                      : "border-line bg-transparent",
                  )}
                >
                  <header className="flex items-baseline justify-between gap-3">
                    <p className="min-w-0 truncate text-xs font-medium text-ink">
                      <span className="font-mono text-mist">#{passage.rank}</span>{" "}
                      {paper?.title ?? `Paper ${shortChecksum(passage.document_checksum)}`}
                    </p>
                    <span className="shrink-0 font-mono text-[11px] text-mist">
                      {passage.score.toFixed(3)}
                    </span>
                  </header>
                  <p className="mt-0.5 text-[11px] text-mist">
                    {sectionLabel(passage.section)} · p. {passage.page_number} ·{" "}
                    {passage.reachedPrompt ? "used in the prompt" : "retrieved, not used"}
                  </p>
                  <p className="mt-2 line-clamp-6 text-[13px] leading-relaxed text-ink/85">
                    {passage.text}
                  </p>
                </article>
              );
            })
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
