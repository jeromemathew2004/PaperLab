"use client";

import { FileText, Quotes } from "@phosphor-icons/react";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { usePaperByChecksum } from "@/hooks/use-papers";
import { byline, metaLine, sectionLabel, shortChecksum } from "@/lib/format";
import type { Citation } from "@/lib/types";

/** The right-side panel a citation chip opens: the exact passage it points
 * to, via the chunk data the answer already carries -- no separate request,
 * no PDF renderer needed.
 *
 * The passage is shown *with its paper*, not just a page number. A citation
 * that reads "Methodology · p. 4" is unverifiable when a library holds
 * seventeen papers -- which paper's page 4 is the entire question -- so the
 * checksum on the citation is resolved back to the library entry it names. */
export function SourcePanel({
  citation,
  onOpenChange,
}: {
  citation: Citation | null;
  onOpenChange: (open: boolean) => void;
}) {
  const paperFor = usePaperByChecksum();
  const paper = citation ? paperFor(citation.document_checksum) : undefined;

  return (
    <Sheet open={citation !== null} onOpenChange={onOpenChange}>
      <SheetContent className="w-full sm:max-w-md">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <Quotes size={16} weight="fill" className="text-verified" />
            Cited passage
          </SheetTitle>
          {citation && (
            <SheetDescription>
              Marker [{citation.marker}] · {sectionLabel(citation.section)} · page{" "}
              {citation.page_number}
            </SheetDescription>
          )}
        </SheetHeader>

        {citation && (
          <div className="flex min-h-0 flex-col gap-4 overflow-y-auto px-4 pb-6">
            <div className="flex items-start gap-2 rounded-lg border border-line bg-muted/40 px-3 py-2.5">
              <FileText size={15} weight="regular" className="mt-0.5 shrink-0 text-mist" />
              <div className="min-w-0">
                <p className="text-sm leading-snug font-medium text-ink">
                  {paper?.title ?? "Paper not in the current library"}
                </p>
                <p className="mt-0.5 text-xs text-mist">
                  {paper
                    ? metaLine(byline(paper.authors), paper.year, `${paper.page_count} pages`)
                    : `checksum ${shortChecksum(citation.document_checksum)}`}
                </p>
              </div>
            </div>

            <blockquote className="border-l-2 border-verified/50 pl-3">
              <p className="text-[15px] leading-relaxed text-ink">{citation.text}</p>
            </blockquote>

            <p className="text-xs text-mist">
              This is the exact indexed passage the answer drew on — chunk{" "}
              <span className="font-mono">{citation.chunk_id.slice(0, 12)}</span>, not a
              re-retrieval or a paraphrase.
            </p>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
