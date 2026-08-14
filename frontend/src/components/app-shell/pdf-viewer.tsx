"use client";

import { FileText } from "@phosphor-icons/react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { usePaperFileUrl } from "@/hooks/use-paper-file";
import type { PaperSummary } from "@/lib/types";

/** The PDF a sidebar row opens -- the same click-to-expand pattern the
 * composer's pasted-content card uses, sized for a real document rather than
 * a paragraph of text. Rendered by the browser's own PDF viewer via an
 * object-URL `<iframe>`, so no PDF-rendering library is needed. */
export function PdfViewer({
  paper,
  onOpenChange,
}: {
  paper: PaperSummary | null;
  onOpenChange: (open: boolean) => void;
}) {
  const { url, isLoading, isError } = usePaperFileUrl(paper?.id ?? null);

  return (
    <Dialog open={paper !== null} onOpenChange={onOpenChange}>
      <DialogContent className="flex h-[90vh] w-full max-w-4xl flex-col sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FileText size={16} weight="regular" className="text-mist" />
            {paper?.title ?? "Paper"}
          </DialogTitle>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-hidden rounded-lg border border-line">
          {isLoading ? (
            <div className="flex h-full items-center justify-center text-sm text-mist">
              Loading…
            </div>
          ) : isError || !url ? (
            <div className="flex h-full items-center justify-center text-sm text-mist">
              Couldn&apos;t load the PDF.
            </div>
          ) : (
            <iframe src={url} title={paper?.title ?? "PDF"} className="h-full w-full" />
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
