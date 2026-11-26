"use client";

import { TreeStructure } from "@phosphor-icons/react";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Badge } from "@/components/ui/badge";
import type { ChatMessage } from "@/hooks/use-chat";

/** The right-side panel behind an assistant message's "View trace" button --
 * every step the agentic run took (`core/trace.py`), in order. Empty for the
 * linear pipeline, so the caller only offers this when a message actually
 * has one. */
export function TracePanel({
  message,
  onOpenChange,
}: {
  message: ChatMessage | null;
  onOpenChange: (open: boolean) => void;
}) {
  const trace = message?.trace ?? [];

  return (
    <Sheet open={message !== null} onOpenChange={onOpenChange}>
      <SheetContent className="w-full sm:max-w-lg">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <TreeStructure size={16} weight="regular" className="text-mist" />
            Agent trace
          </SheetTitle>
          <SheetDescription>
            {trace.length} step{trace.length === 1 ? "" : "s"} across the run that produced this answer.
          </SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-3 overflow-y-auto px-4 pb-6">
          {trace.map((event, index) => (
            <div key={index} className="rounded-lg border border-line p-3">
              <div className="flex items-center gap-2">
                <Badge variant="outline" className="font-mono text-[11px] font-normal capitalize">
                  {event.agent}
                </Badge>
                <span className="text-sm font-medium text-ink">{event.step}</span>
              </div>
              {Object.keys(event.detail).length > 0 && (
                <dl className="mt-2 flex flex-col gap-1">
                  {Object.entries(event.detail).map(([key, value]) => (
                    <div key={key} className="flex gap-2 text-xs leading-relaxed">
                      <dt className="shrink-0 text-mist">{key}</dt>
                      <dd className="min-w-0 break-words text-ink/80">{value}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </div>
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}
