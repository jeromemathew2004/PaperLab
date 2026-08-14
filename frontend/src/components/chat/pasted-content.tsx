"use client";

import { useState } from "react";
import { X } from "@phosphor-icons/react";
import { Badge } from "@/components/ui/badge";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";

export interface PastedContentValue {
  text: string;
  lineCount: number;
  sizeBytes: number;
}

function formatSize(bytes: number): string {
  return `${(bytes / 1024).toFixed(2)} KB`;
}

/** A large paste collapses into this card instead of flooding the textarea --
 * click it to read the full text in a dialog. */
export function PastedContentCard({
  content,
  onRemove,
}: {
  content: PastedContentValue;
  onRemove: () => void;
}) {
  const [open, setOpen] = useState(false);

  return (
    <div className="relative w-32 shrink-0">
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={`Read the pasted content in full (${content.lineCount} lines)`}
        className="flex h-28 w-32 flex-col overflow-hidden rounded-xl border border-ink/10 bg-muted/50 p-2 text-left transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none dark:border-ink/15"
      >
        <span className="line-clamp-5 flex-1 overflow-hidden whitespace-pre-wrap break-words font-mono text-[10px] leading-tight text-mist">
          {content.text}
        </span>
        <Badge variant="outline" className="mt-1 w-fit shrink-0 text-[10px] uppercase">
          Pasted
        </Badge>
      </button>
      <button
        type="button"
        onClick={onRemove}
        aria-label="Remove pasted content"
        className="absolute -top-2 -left-2 flex size-5 items-center justify-center rounded-full border border-ink/15 bg-card text-mist shadow-sm hover:text-ink"
      >
        <X size={10} weight="bold" />
      </button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Pasted content</DialogTitle>
          </DialogHeader>
          <p className="text-xs text-mist">
            {formatSize(content.sizeBytes)} · {content.lineCount} lines · Formatting may be
            inconsistent from source
          </p>
          <ScrollArea className="h-96 rounded-lg border border-line">
            <pre className="whitespace-pre-wrap break-words p-3 font-mono text-xs text-ink">
              {content.text}
            </pre>
          </ScrollArea>
        </DialogContent>
      </Dialog>
    </div>
  );
}
