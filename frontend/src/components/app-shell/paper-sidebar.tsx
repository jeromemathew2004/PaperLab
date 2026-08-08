"use client";

import { type ChangeEvent, useRef } from "react";
import { FileText, UploadSimple } from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import { usePapers } from "@/hooks/use-papers";
import { useUploadJobs } from "@/hooks/use-upload-jobs";
import { PaperRow } from "./paper-row";
import { UploadRow } from "./upload-row";

export function PaperSidebar() {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const papersQuery = usePapers();
  const { activeJobIds, startUpload, settleJob, isUploading } = useUploadJobs();

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) startUpload(file);
  }

  const papers = papersQuery.data?.items ?? [];

  return (
    <>
      <div className="p-4">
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
          Upload a paper
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto px-2">
        {papersQuery.isLoading ? (
          <div className="flex flex-col gap-2 px-2 py-1">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-10 animate-pulse rounded-md bg-muted" />
            ))}
          </div>
        ) : papersQuery.isError ? (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-4 py-10 text-center">
            <p className="text-sm text-mist">Couldn&apos;t load your papers.</p>
            <button
              type="button"
              onClick={() => papersQuery.refetch()}
              className="text-sm text-verified underline underline-offset-2"
            >
              Try again
            </button>
          </div>
        ) : papers.length === 0 && activeJobIds.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-4 py-10 text-center">
            <FileText size={22} weight="light" className="text-mist" />
            <p className="text-sm text-mist">
              No papers yet. Upload a PDF to start asking questions.
            </p>
          </div>
        ) : (
          <div className="flex flex-col">
            {activeJobIds.map((jobId) => (
              <UploadRow key={jobId} jobId={jobId} onSettled={settleJob} />
            ))}
            {papers.map((paper) => (
              <PaperRow key={paper.id} paper={paper} />
            ))}
          </div>
        )}
      </div>
    </>
  );
}
