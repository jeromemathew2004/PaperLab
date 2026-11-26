"use client";

import { type ChangeEvent, useCallback, useMemo, useRef, useState } from "react";
import { FileText, MagnifyingGlass, UploadSimple } from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { usePapers } from "@/hooks/use-papers";
import { useUploadJobs } from "@/hooks/use-upload-jobs";
import type { PaperSummary } from "@/lib/types";
import { PaperDetail } from "./paper-detail";
import { PaperRow } from "./paper-row";
import { PdfViewer } from "./pdf-viewer";
import { ReindexJobWatcher } from "./reindex-watcher";
import { UploadRow } from "./upload-row";

/** Above this many papers, scanning a list stops working and a filter earns
 * its space. Below it, the filter is one more control between the user and
 * a list they can already read. */
const FILTER_THRESHOLD = 8;

interface ReindexJob {
  jobId: string;
  paperId: string;
}

/** The library column. On mobile the same component is rendered inside a
 * sheet; the paper-detail sheet it owns then stacks on top of that one,
 * which is why opening a paper deliberately does *not* close the library --
 * unmounting the parent sheet would take the detail panel down with it. */
export function PaperSidebar() {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const papersQuery = usePapers();
  const { activeJobIds, startUpload, settleJob, isUploading } = useUploadJobs();
  const [openPaper, setOpenPaper] = useState<PaperSummary | null>(null);
  const [viewedPaper, setViewedPaper] = useState<PaperSummary | null>(null);
  const [reindexJobs, setReindexJobs] = useState<ReindexJob[]>([]);
  const [filter, setFilter] = useState("");

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) startUpload(file);
  }

  const handleReindexQueued = useCallback((jobId: string, paperId: string) => {
    setReindexJobs((prev) => [...prev, { jobId, paperId }]);
  }, []);

  const handleReindexSettled = useCallback((jobId: string) => {
    setReindexJobs((prev) => prev.filter((job) => job.jobId !== jobId));
  }, []);

  const handleOpenPaper = useCallback((paper: PaperSummary) => {
    setOpenPaper(paper);
  }, []);

  const papers = useMemo(() => papersQuery.data?.items ?? [], [papersQuery.data]);
  const reindexingIds = useMemo(
    () => new Set(reindexJobs.map((job) => job.paperId)),
    [reindexJobs],
  );

  const visible = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    if (!needle) return papers;
    return papers.filter((paper) =>
      [paper.title ?? "", ...paper.authors, String(paper.year ?? "")]
        .join(" ")
        .toLowerCase()
        .includes(needle),
    );
  }, [papers, filter]);

  const readyCount = papers.filter((paper) => paper.status === "ready").length;
  const total = papersQuery.data?.total ?? papers.length;
  const isEmpty = papers.length === 0 && activeJobIds.length === 0;

  return (
    <>
      {reindexJobs.map((job) => (
        <ReindexJobWatcher key={job.jobId} jobId={job.jobId} onSettled={handleReindexSettled} />
      ))}

      <div className="flex flex-col gap-3 p-4 pb-3">
        <input
          ref={fileInputRef}
          type="file"
          accept="application/pdf"
          className="hidden"
          onChange={handleFileChange}
        />
        <Button
          className="w-full justify-start gap-2"
          size="sm"
          onClick={() => fileInputRef.current?.click()}
          disabled={isUploading}
        >
          <UploadSimple size={16} weight="bold" />
          {isUploading ? "Uploading…" : "Upload a paper"}
        </Button>

        {papers.length > 0 && (
          <p className="text-xs text-mist">
            {readyCount} of {total} indexed
            {total > papers.length && ` · showing ${papers.length}`}
          </p>
        )}

        {papers.length > FILTER_THRESHOLD && (
          <div className="relative">
            <MagnifyingGlass
              size={14}
              weight="regular"
              aria-hidden
              className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-mist"
            />
            <input
              type="search"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              aria-label="Filter papers by title, author or year"
              placeholder="Filter papers…"
              className="h-8 w-full rounded-md border border-line bg-card pr-2 pl-8 text-sm text-ink placeholder:text-mist focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
            />
          </div>
        )}
      </div>

      <div className="flex-1 overflow-y-auto px-2 pb-4">
        {papersQuery.isLoading ? (
          <div className="flex flex-col gap-2 px-2 py-1">
            {[0, 1, 2].map((index) => (
              <Skeleton key={index} className="h-10" />
            ))}
            <span className="sr-only" role="status">
              Loading your papers
            </span>
          </div>
        ) : papersQuery.isError ? (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-4 py-10 text-center">
            <p className="text-sm text-mist">Couldn&apos;t load your papers.</p>
            <button
              type="button"
              onClick={() => papersQuery.refetch()}
              className="rounded text-sm text-verified underline underline-offset-2 focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
            >
              Try again
            </button>
          </div>
        ) : isEmpty ? (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-4 py-10 text-center">
            <FileText size={22} weight="light" className="text-mist" />
            <p className="text-sm text-mist">No papers yet. Upload a PDF to start asking questions.</p>
          </div>
        ) : (
          <div className="flex flex-col">
            {activeJobIds.map((jobId) => (
              <UploadRow key={jobId} jobId={jobId} onSettled={settleJob} />
            ))}
            {visible.map((paper) => (
              <PaperRow
                key={paper.id}
                paper={paper}
                selected={openPaper?.id === paper.id}
                busy={reindexingIds.has(paper.id)}
                onOpen={handleOpenPaper}
              />
            ))}
            {visible.length === 0 && (
              <p className="px-2 py-6 text-center text-sm text-mist">
                No papers match “{filter}”.
              </p>
            )}
          </div>
        )}
      </div>

      <PaperDetail
        paper={openPaper}
        onOpenChange={(open) => !open && setOpenPaper(null)}
        onViewPdf={setViewedPaper}
        onReindexQueued={handleReindexQueued}
      />
      <PdfViewer paper={viewedPaper} onOpenChange={(open) => !open && setViewedPaper(null)} />
    </>
  );
}
