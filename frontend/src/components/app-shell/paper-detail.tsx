"use client";

import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import {
  ArrowClockwise,
  ArrowSquareOut,
  FileText,
  Trash,
  WarningCircle,
} from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useDeletePaper, usePaper, usePaperChunks, useReindexPaper } from "@/hooks/use-papers";
import { formatDateTime, metaLine, sectionLabel } from "@/lib/format";
import type { PaperSummary } from "@/lib/types";
import { PaperStatusBadge } from "./paper-status";

const CHUNK_PREVIEW_LIMIT = 8;

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-mist">{label}</dt>
      <dd className="mt-0.5 text-sm break-words text-ink">{children}</dd>
    </div>
  );
}

/** Everything the ingestion pipeline extracted from one paper, plus the two
 * operations that can be run against it.
 *
 * This is where metadata extraction becomes visible as a feature rather than
 * an implementation detail: title, authors, year, DOI and keywords are all
 * *parsed out of the PDF*, and a paper that came through with a missing
 * title is showing a real extraction outcome, not a UI gap. Saying "not
 * extracted" is therefore the correct thing to render -- and the reason the
 * reindex button next to it matters. */
export function PaperDetail({
  paper,
  onOpenChange,
  onViewPdf,
  onReindexQueued,
}: {
  paper: PaperSummary | null;
  onOpenChange: (open: boolean) => void;
  onViewPdf: (paper: PaperSummary) => void;
  onReindexQueued: (jobId: string, paperId: string) => void;
}) {
  const detailQuery = usePaper(paper?.id ?? null);
  const chunksQuery = usePaperChunks(paper?.id ?? null, CHUNK_PREVIEW_LIMIT);
  const reindexPaper = useReindexPaper();
  const deletePaper = useDeletePaper();
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const detail = detailQuery.data;

  function handleReindex() {
    if (!paper) return;
    reindexPaper.mutate(
      { paperId: paper.id },
      {
        onSuccess: (job) => {
          onReindexQueued(job.id, paper.id);
          toast.success("Reindexing queued", {
            description: "The PDF is re-parsed and its metadata, chunks and vectors rebuilt.",
          });
        },
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : "Could not queue the reindex.");
        },
      },
    );
  }

  function handleDelete() {
    if (!paper) return;
    deletePaper.mutate(paper.id, {
      onSuccess: () => {
        toast.success(`Deleted "${paper.title ?? "the paper"}"`);
        onOpenChange(false);
      },
      onError: (error) => {
        toast.error(error instanceof Error ? error.message : "Could not delete the paper.");
      },
    });
  }

  function handleOpenChange(open: boolean) {
    if (!open) setConfirmingDelete(false);
    onOpenChange(open);
  }

  return (
    <Sheet open={paper !== null} onOpenChange={handleOpenChange}>
      <SheetContent className="w-full sm:max-w-lg">
        <SheetHeader>
          <SheetTitle className="pr-8 leading-snug">
            {paper?.title ?? "Untitled paper"}
          </SheetTitle>
          <SheetDescription>
            {paper && metaLine(`${paper.page_count} pages`, formatDateTime(paper.created_at))}
          </SheetDescription>
        </SheetHeader>

        {paper && (
          <div className="flex min-h-0 flex-col gap-5 overflow-y-auto px-4 pb-6">
            <div className="flex flex-wrap items-center gap-2">
              <PaperStatusBadge status={paper.status} />
              <span className="text-xs text-mist">
                {detail ? `${detail.chunk_count} indexed passages` : "counting passages…"}
              </span>
            </div>

            {paper.status === "failed" && (
              <p className="flex items-start gap-2 rounded-lg border border-flag/30 bg-flag/5 px-3 py-2 text-xs leading-relaxed text-flag">
                <WarningCircle size={14} weight="regular" className="mt-0.5 shrink-0" />
                Indexing did not finish, so this paper is not searchable. Reindexing re-runs the
                whole pipeline against the stored PDF.
              </p>
            )}

            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" onClick={() => onViewPdf(paper)}>
                <ArrowSquareOut size={14} weight="regular" />
                Open PDF
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={handleReindex}
                disabled={reindexPaper.isPending || paper.status === "processing"}
              >
                <ArrowClockwise size={14} weight="regular" />
                {reindexPaper.isPending ? "Queueing…" : "Reindex"}
              </Button>
              {confirmingDelete ? (
                <span className="flex items-center gap-2">
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={handleDelete}
                    disabled={deletePaper.isPending}
                  >
                    <Trash size={14} weight="regular" />
                    Confirm delete
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setConfirmingDelete(false)}>
                    Cancel
                  </Button>
                </span>
              ) : (
                <Button variant="ghost" size="sm" onClick={() => setConfirmingDelete(true)}>
                  <Trash size={14} weight="regular" />
                  Delete
                </Button>
              )}
            </div>

            {confirmingDelete && (
              <p className="text-xs leading-relaxed text-mist">
                This removes the paper, its passages, and its vectors. Answers can no longer cite
                it.
              </p>
            )}

            <section>
              <h3 className="text-xs font-medium tracking-wide text-mist uppercase">
                Extracted metadata
              </h3>
              {detailQuery.isLoading ? (
                <div className="mt-2 flex flex-col gap-2">
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-4 w-1/2" />
                </div>
              ) : detailQuery.isError ? (
                <p className="mt-2 text-sm text-mist">Couldn&apos;t load this paper&apos;s details.</p>
              ) : detail ? (
                <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-3">
                  <Field label="Authors">
                    {detail.authors.length > 0 ? detail.authors.join(", ") : <Missing />}
                  </Field>
                  <Field label="Year">{detail.year ?? <Missing />}</Field>
                  <Field label="DOI">
                    {detail.doi ? <span className="font-mono text-xs">{detail.doi}</span> : <Missing />}
                  </Field>
                  <Field label="Checksum">
                    <span className="font-mono text-xs">{detail.checksum.slice(0, 16)}…</span>
                  </Field>
                  {detail.keywords.length > 0 && (
                    <div className="col-span-2">
                      <Field label="Keywords">{detail.keywords.join(" · ")}</Field>
                    </div>
                  )}
                  {detail.abstract && (
                    <div className="col-span-2">
                      <dt className="text-xs text-mist">Abstract</dt>
                      <dd className="mt-1 max-h-40 overflow-y-auto text-sm leading-relaxed text-ink">
                        {detail.abstract}
                      </dd>
                    </div>
                  )}
                </dl>
              ) : null}
            </section>

            <section>
              <h3 className="text-xs font-medium tracking-wide text-mist uppercase">
                Indexed passages
              </h3>
              <p className="mt-1 text-xs text-mist">
                What retrieval searches over. First {CHUNK_PREVIEW_LIMIT} in reading order.
              </p>
              {chunksQuery.isLoading ? (
                <div className="mt-2 flex flex-col gap-2">
                  <Skeleton className="h-12 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : chunksQuery.data && chunksQuery.data.items.length > 0 ? (
                <ol className="mt-2 flex flex-col gap-2">
                  {chunksQuery.data.items.map((chunk) => (
                    <li key={chunk.id} className="rounded-lg border border-line p-2.5">
                      <p className="text-[11px] text-mist">
                        {metaLine(
                          `#${chunk.index}`,
                          sectionLabel(chunk.section),
                          `p. ${chunk.page_number}`,
                        )}
                      </p>
                      <p className="mt-1 line-clamp-3 text-[13px] leading-relaxed text-ink/85">
                        {chunk.text}
                      </p>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="mt-2 rounded-lg border border-dashed border-line px-3 py-4 text-center text-xs text-mist">
                  <FileText size={16} weight="light" className="mx-auto mb-1 text-mist" />
                  No passages indexed yet.
                </p>
              )}
            </section>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}

function Missing() {
  return <span className="text-mist italic">not extracted</span>;
}
