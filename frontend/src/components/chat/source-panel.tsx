"use client";

import { FileText } from "@phosphor-icons/react";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import type { Citation, SectionKind } from "@/lib/types";

const SECTION_LABELS: Record<SectionKind, string> = {
  front_matter: "Front matter",
  abstract: "Abstract",
  introduction: "Introduction",
  related_work: "Related work",
  methodology: "Methodology",
  results: "Results",
  discussion: "Discussion",
  conclusion: "Conclusion",
  references: "References",
  appendix: "Appendix",
  acknowledgements: "Acknowledgements",
  other: "Other",
};

/** The right-side panel a citation chip opens: the exact passage it points
 * to, via the chunk data the answer already carries -- no separate request,
 * no PDF renderer needed. */
export function SourcePanel({
  citation,
  onOpenChange,
}: {
  citation: Citation | null;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Sheet open={citation !== null} onOpenChange={onOpenChange}>
      <SheetContent>
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <FileText size={16} weight="regular" className="text-mist" />
            Source
          </SheetTitle>
          {citation && (
            <SheetDescription>
              {SECTION_LABELS[citation.section]} · p. {citation.page_number}
            </SheetDescription>
          )}
        </SheetHeader>
        {citation && (
          <div className="overflow-y-auto px-4 pb-4">
            <p className="font-mono text-sm leading-relaxed text-ink">{citation.text}</p>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
