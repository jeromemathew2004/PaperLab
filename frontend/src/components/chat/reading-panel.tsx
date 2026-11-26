"use client";

import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import type { ChatMessage } from "@/hooks/use-chat";
import type { Citation } from "@/lib/types";
import { AnswerSources } from "./answer-sources";
import { CompareDocument } from "./compare-document";
import { MessageText } from "./message-text";
import { ReviewDocument } from "./review-document";

function panelTitle(message: ChatMessage | null): string {
  if (message?.review) return "Literature review";
  if (message?.compare) return "Paper comparison";
  return "Answer";
}

function panelSubtitle(message: ChatMessage | null): string | null {
  if (message?.review) return message.review.topic;
  if (message?.compare) return `Compared on ${message.compare.focus}`;
  return message?.question ?? null;
}

/** A wide right-side panel for reading long-form generated content -- any
 * assistant answer someone wants more room to read, or a completed
 * literature review or paper comparison shown with its full section
 * structure. Deliberately wider than `SourcePanel` (a passage is a few
 * sentences; a review or comparison is pages). */
export function ReadingPanel({
  message,
  onOpenChange,
  onSelectCitation,
}: {
  message: ChatMessage | null;
  onOpenChange: (open: boolean) => void;
  onSelectCitation: (citation: Citation) => void;
}) {
  const subtitle = panelSubtitle(message);

  return (
    <Sheet open={message !== null} onOpenChange={onOpenChange}>
      <SheetContent className="w-full sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle>{panelTitle(message)}</SheetTitle>
          {subtitle && <SheetDescription className="line-clamp-2">{subtitle}</SheetDescription>}
        </SheetHeader>
        {message && (
          <div className="min-h-0 overflow-y-auto px-4 pb-8 sm:px-6">
            {message.review ? (
              <ReviewDocument review={message.review} onSelectCitation={onSelectCitation} />
            ) : message.compare ? (
              <CompareDocument comparison={message.compare} onSelectCitation={onSelectCitation} />
            ) : (
              <>
                <MessageText
                  text={message.text}
                  citations={message.citations}
                  onSelectCitation={onSelectCitation}
                />
                <AnswerSources
                  citations={message.citations}
                  onSelectCitation={onSelectCitation}
                />
              </>
            )}
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
