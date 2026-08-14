"use client";

import {
  type ChangeEvent,
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { ArrowUp, Plus, Scales, Stack, Stop, X } from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useUploadJobs } from "@/hooks/use-upload-jobs";
import { cn } from "@/lib/utils";
import { CompareDialog } from "./compare-dialog";
import { PastedContentCard, type PastedContentValue } from "./pasted-content";

const MAX_HEIGHT_PX = 160;
/** Stable ids: the composer is rendered once per view, and the label and
 * hint both have to point at the field for a screen reader to announce
 * either of them. */
const FIELD_ID = "composer-input";
const HINT_ID = "composer-hint";
/** A paste past either threshold is treated as "large" and collapses into a
 * card instead of flooding the textarea. */
const LARGE_PASTE_CHAR_THRESHOLD = 800;
const LARGE_PASTE_LINE_THRESHOLD = 8;

export function Composer({
  onSend,
  onRequestReview,
  onRequestCompare,
  disabled,
  isGenerating = false,
  onStop,
  standalone = false,
}: {
  onSend: (question: string) => void;
  onRequestReview: (topic: string) => void;
  onRequestCompare: (papers: { id: string; title: string | null }[], focus?: string) => void;
  disabled: boolean;
  /** True while an answer is actively streaming and can be interrupted --
   * swaps the send button for a stop button. Not offered for a review or
   * comparison in flight: those are background jobs with no cancel
   * endpoint, so `onStop` wouldn't do anything for them. */
  isGenerating?: boolean;
  onStop?: () => void;
  /** Renders just the input field, unwrapped -- for the centered empty
   * state, where the surrounding layout already handles placement, instead
   * of the padded strip docked to the bottom of an active thread. */
  standalone?: boolean;
}) {
  const [value, setValue] = useState("");
  const [pastedContent, setPastedContent] = useState<PastedContentValue | null>(null);
  const [isDraggingOver, setIsDraggingOver] = useState(false);
  const [reviewMode, setReviewMode] = useState(false);
  const [compareDialogOpen, setCompareDialogOpen] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const { startUpload, isUploading } = useUploadJobs();

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT_PX)}px`;
  }, [value]);

  function submit() {
    const trimmed = value.trim();
    const combined = pastedContent
      ? trimmed
        ? `${trimmed}\n\n${pastedContent.text}`
        : pastedContent.text
      : trimmed;
    if (!combined || disabled) return;
    if (reviewMode) {
      onRequestReview(combined);
      setReviewMode(false);
    } else {
      onSend(combined);
    }
    setValue("");
    setPastedContent(null);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  }

  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const text = event.clipboardData.getData("text/plain");
    const lineCount = text.split("\n").length;
    if (text.length < LARGE_PASTE_CHAR_THRESHOLD && lineCount < LARGE_PASTE_LINE_THRESHOLD) return;
    event.preventDefault();
    setPastedContent({ text, lineCount, sizeBytes: new Blob([text]).size });
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) startUpload(file);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    setIsDraggingOver(true);
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    if (event.currentTarget.contains(event.relatedTarget as Node | null)) return;
    setIsDraggingOver(false);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDraggingOver(false);
    const file = event.dataTransfer.files[0];
    if (file) startUpload(file);
  }

  const field = (
    <div
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        "relative mx-auto flex max-w-2xl flex-col gap-2 rounded-[28px] border p-4 shadow-xl transition-colors",
        isDraggingOver ? "border-verified bg-verified/5" : "border-ink/10 bg-card dark:border-ink/15",
      )}
    >
      {isDraggingOver && (
        <div className="pointer-events-none absolute inset-2 z-10 flex items-center justify-center rounded-[20px] border-2 border-dashed border-verified bg-card/90 text-sm font-medium text-verified">
          Drop PDF to upload
        </div>
      )}
      {reviewMode && (
        <div className="flex items-center gap-1.5 px-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-verified/15 px-2 py-0.5 text-xs font-medium text-verified-ink">
            <Stack size={12} weight="bold" />
            Literature review
          </span>
          <button
            type="button"
            onClick={() => setReviewMode(false)}
            aria-label="Cancel literature review mode"
            className="rounded p-0.5 text-mist hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-verified"
          >
            <X size={12} weight="bold" />
          </button>
        </div>
      )}
      {pastedContent && (
        <div className="px-2">
          <PastedContentCard content={pastedContent} onRemove={() => setPastedContent(null)} />
        </div>
      )}
      <label htmlFor={FIELD_ID} className="sr-only">
        {reviewMode ? "Literature review topic" : "Question about your papers"}
      </label>
      <textarea
        id={FIELD_ID}
        ref={textareaRef}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={handleKeyDown}
        onPaste={handlePaste}
        aria-describedby={HINT_ID}
        placeholder={
          reviewMode ? "What topic should the review cover?" : "Ask a question about your papers…"
        }
        rows={1}
        className="max-h-40 min-h-6 w-full resize-none bg-transparent px-2 text-[15px] text-ink placeholder:text-mist focus:outline-none"
      />
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1">
          <input
            ref={fileInputRef}
            type="file"
            accept="application/pdf"
            className="hidden"
            onChange={handleFileChange}
          />
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isUploading}
                  aria-label="Upload a paper"
                  className="rounded-full"
                >
                  <Plus size={18} weight="bold" />
                </Button>
              }
            />
            <TooltipContent>Upload a paper</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  onClick={() => setReviewMode((mode) => !mode)}
                  aria-label="Generate a literature review"
                  aria-pressed={reviewMode}
                  className={cn(
                    "rounded-full",
                    reviewMode && "bg-verified/15 text-verified-ink",
                  )}
                >
                  <Stack size={16} weight="bold" />
                </Button>
              }
            />
            <TooltipContent>Generate a literature review</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  onClick={() => setCompareDialogOpen(true)}
                  aria-label="Compare papers"
                  className="rounded-full"
                >
                  <Scales size={16} weight="bold" />
                </Button>
              }
            />
            <TooltipContent>Compare papers</TooltipContent>
          </Tooltip>
        </div>
        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                type="button"
                size="icon-sm"
                onClick={isGenerating ? onStop : submit}
                disabled={!isGenerating && (disabled || (value.trim().length === 0 && !pastedContent))}
                aria-label={isGenerating ? "Stop generating" : reviewMode ? "Generate review" : "Send question"}
                className="rounded-full"
              >
                {isGenerating ? (
                  <Stop size={14} weight="fill" />
                ) : (
                  <ArrowUp size={16} weight="bold" />
                )}
              </Button>
            }
          />
          <TooltipContent>
            {isGenerating ? "Stop generating" : reviewMode ? "Generate review" : "Send question"}
          </TooltipContent>
        </Tooltip>
      </div>
    </div>
  );

  const disclaimer = (
    <p id={HINT_ID} className="mt-2 text-center text-xs text-mist">
      Answers are generated. Check the cited passages before relying on one.
    </p>
  );

  const compareDialog = (
    <CompareDialog open={compareDialogOpen} onOpenChange={setCompareDialogOpen} onCompare={onRequestCompare} />
  );

  if (standalone) {
    return (
      <div>
        {field}
        {disclaimer}
        {compareDialog}
      </div>
    );
  }

  return (
    <div className="px-4 pb-4 sm:px-6 sm:pb-5">
      {field}
      {disclaimer}
      {compareDialog}
    </div>
  );
}
