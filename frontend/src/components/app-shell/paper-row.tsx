"use client";

import { memo } from "react";
import { DotsThree } from "@phosphor-icons/react";
import { byline, metaLine } from "@/lib/format";
import type { PaperSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { PaperStatusDot, paperStatusLabel } from "./paper-status";

/** One paper the backend already knows about -- ready, still processing
 * (re-embedding after a reindex), or failed. A fresh upload isn't this; see
 * `UploadRow`, which tracks the job until a paper row exists at all.
 *
 * The whole row opens the paper's detail panel; delete lives inside that
 * panel behind a confirmation rather than as a one-click icon in a list.
 * Losing a paper's vectors to a mis-click on a 14px target -- and with it
 * every answer that could cite it -- is not a recoverable mistake without
 * re-uploading and re-indexing the file. */
function PaperRowImpl({
  paper,
  selected,
  busy = false,
  onOpen,
}: {
  paper: PaperSummary;
  selected: boolean;
  /** A reindex is queued or running for this paper. The row shows it before
   * the paper's own status catches up -- `core.reindex` flips the row to
   * `processing` only after re-parsing, which is most of the wait. */
  busy?: boolean;
  onOpen: (paper: PaperSummary) => void;
}) {
  const subtitle = busy ? "Reindexing…" : metaLine(byline(paper.authors), paper.year);

  return (
    <button
      type="button"
      onClick={() => onOpen(paper)}
      className={cn(
        "group flex w-full min-w-0 items-center gap-2 rounded-md px-2 py-2 text-left transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none",
        selected && "bg-verified/10",
      )}
    >
      <PaperStatusDot status={busy ? "processing" : paper.status} />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm text-ink">{paper.title ?? "Untitled paper"}</span>
        <span className="block truncate text-xs text-mist">
          {subtitle || paperStatusLabel(paper.status)}
        </span>
      </span>
      <DotsThree
        size={16}
        weight="bold"
        aria-hidden
        className="shrink-0 text-mist opacity-0 transition-opacity group-hover:opacity-100"
      />
    </button>
  );
}

export const PaperRow = memo(PaperRowImpl);
