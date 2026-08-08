"use client";

import { Trash } from "@phosphor-icons/react";
import { toast } from "sonner";
import { useDeletePaper } from "@/hooks/use-papers";
import type { PaperSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS_DOT: Record<PaperSummary["status"], string> = {
  processing: "bg-mist/60 animate-pulse",
  ready: "bg-verified",
  failed: "bg-flag",
};

/** One paper the backend already knows about -- ready, still processing
 * (re-embedding after a reindex), or failed. A fresh upload isn't this; see
 * `UploadRow`, which tracks the job until a paper row exists at all. */
export function PaperRow({ paper }: { paper: PaperSummary }) {
  const deletePaper = useDeletePaper();

  function handleDelete() {
    deletePaper.mutate(paper.id, {
      onError: (error) => {
        toast.error(error instanceof Error ? error.message : "Could not delete the paper.");
      },
    });
  }

  const byline =
    paper.authors.length > 1
      ? `${paper.authors[0]} et al.`
      : (paper.authors[0] ?? null);
  const subtitle = [byline, paper.year].filter(Boolean).join(" · ");

  return (
    <div className="group flex items-center gap-2 rounded-md px-2 py-2 hover:bg-muted">
      <span
        aria-hidden
        className={cn("size-1.5 shrink-0 rounded-full", STATUS_DOT[paper.status])}
      />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-ink">{paper.title ?? "Untitled paper"}</p>
        {subtitle && <p className="truncate text-xs text-mist">{subtitle}</p>}
      </div>
      <button
        type="button"
        onClick={handleDelete}
        disabled={deletePaper.isPending}
        aria-label={`Delete ${paper.title ?? "this paper"}`}
        className="shrink-0 rounded p-1 text-mist opacity-50 transition-opacity hover:text-flag focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-verified focus-visible:ring-offset-1 group-hover:opacity-100 disabled:opacity-30"
      >
        <Trash size={14} weight="regular" />
      </button>
    </div>
  );
}
