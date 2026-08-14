"use client";

import { CheckCircle, WarningCircle } from "@phosphor-icons/react";
import type { ChatMessage } from "@/hooks/use-chat";

/** How the answer was produced, in one line of plain facts.
 *
 * Deliberately not a row of decorative badges: each item here changes how
 * much a reader should trust the text above it. Grounding says whether any
 * claim resolved to a passage at all; the pipeline and model say what
 * produced it; the retrieval counts say how much evidence was considered
 * versus how much reached the prompt, which is the single most useful number
 * for telling "the corpus had nothing" apart from "the model ignored what it
 * was given". */
export function AnswerProvenance({ message }: { message: ChatMessage }) {
  const metadata = message.runMetadata ?? {};
  const retrieved = message.retrievedChunks?.length ?? 0;
  const used = message.promptChunks?.length ?? 0;
  const critiqueFailed = metadata.critique_supported === "false";
  const partial = metadata.partial === "true";

  const facts: string[] = [];
  if (message.pipeline) {
    facts.push(message.pipeline === "agentic" ? "Agentic pipeline" : "Linear pipeline");
  }
  if (metadata.tasks) facts.push(`${metadata.tasks} sub-questions`);
  if (retrieved > 0) facts.push(`${retrieved} retrieved → ${used} used`);
  if (metadata.reranker && metadata.reranker !== "none") facts.push("reranked");
  if (metadata.model) facts.push(metadata.model);

  const hasGrounding = message.grounded !== undefined;
  if (!hasGrounding && facts.length === 0) return null;

  return (
    <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      {hasGrounding &&
        (message.grounded ? (
          <span className="inline-flex items-center gap-1 text-verified-ink">
            <CheckCircle size={13} weight="fill" className="text-verified" />
            Grounded in {message.citations.length} cited passage
            {message.citations.length === 1 ? "" : "s"}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-flag">
            <WarningCircle size={13} weight="fill" />
            Not grounded — no passage was cited
          </span>
        ))}

      {facts.length > 0 && (
        <span className="text-mist">
          {hasGrounding && <span aria-hidden> · </span>}
          {facts.join(" · ")}
        </span>
      )}

      {partial && (
        <span className="text-mist">· partial run, the budget was reached before every step</span>
      )}

      {critiqueFailed && (
        <span className="inline-flex items-center gap-1 text-flag">
          <WarningCircle size={13} weight="regular" />
          The critique agent could not verify every claim
        </span>
      )}
    </div>
  );
}
