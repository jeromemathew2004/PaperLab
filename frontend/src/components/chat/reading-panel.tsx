"use client";

import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import type { ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { MessageText } from "./message-text";
import { ReviewDocument } from "./review-document";

/** A wide right-side panel for reading long-form generated content -- any
 * assistant answer someone wants more room to read, or a completed
 * literature review shown with its full section structure. Deliberately
 * wider than `SourcePanel` (a passage is a few sentences; a review is
 * pages). */
export function ReadingPanel({
  message,
  onOpenChange,
  onSelectCitation,
}: {
  message: ChatMessage | null;
  onOpenChange: (open: boolean) => void;
  onSelectCitation: (citation: Citation) => void;
}) {
  return (
    <Sheet open={message !== null} onOpenChange={onOpenChange}>
      <SheetContent className="w-full sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle>{message?.review ? "Literature Review" : "Answer"}</SheetTitle>
        </SheetHeader>
        {message && (
          <div className="overflow-y-auto px-4 pb-6">
            {message.review ? (
              <ReviewDocument review={message.review} onSelectCitation={onSelectCitation} />
            ) : (
              <MessageText
                text={message.text}
                citations={message.citations}
                onSelectCitation={onSelectCitation}
              />
            )}
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
