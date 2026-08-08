"use client";

import { useState } from "react";
import { CheckCircle, Circle } from "@phosphor-icons/react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { usePapers } from "@/hooks/use-papers";
import { cn } from "@/lib/utils";

const MAX_PAPERS = 10;
const MIN_PAPERS = 2;

/** Picks the papers a comparison runs over. Selection is explicit here
 * rather than folded into the composer's textarea, since "compare paper A
 * with paper B" isn't a topic you type -- it's a set the user picks from
 * their own library. */
export function CompareDialog({
  open,
  onOpenChange,
  onCompare,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCompare: (papers: { id: string; title: string | null }[], focus?: string) => void;
}) {
  const papersQuery = usePapers();
  const [selected, setSelected] = useState<string[]>([]);
  const [focus, setFocus] = useState("");

  const papers = (papersQuery.data?.items ?? []).filter((paper) => paper.status === "ready");

  function toggle(paperId: string) {
    setSelected((prev) =>
      prev.includes(paperId)
        ? prev.filter((id) => id !== paperId)
        : prev.length < MAX_PAPERS
          ? [...prev, paperId]
          : prev,
    );
  }

  function handleOpenChange(next: boolean) {
    if (!next) {
      setSelected([]);
      setFocus("");
    }
    onOpenChange(next);
  }

  function submit() {
    const chosen = papers.filter((paper) => selected.includes(paper.id));
    if (chosen.length < MIN_PAPERS) return;
    onCompare(chosen, focus);
    handleOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Compare papers</DialogTitle>
        </DialogHeader>

        <p className="text-xs text-mist">
          Pick {MIN_PAPERS}-{MAX_PAPERS} papers from your library to compare side by side.
        </p>

        {papersQuery.isLoading ? (
          <div className="flex flex-col gap-2 py-1">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-10 animate-pulse rounded-md bg-muted" />
            ))}
          </div>
        ) : papers.length < MIN_PAPERS ? (
          <p className="rounded-lg border border-dashed border-line px-4 py-6 text-center text-sm text-mist">
            Upload and index at least {MIN_PAPERS} papers before comparing them.
          </p>
        ) : (
          <ScrollArea className="h-64 rounded-lg border border-line">
            <div className="flex flex-col p-1">
              {papers.map((paper) => {
                const isSelected = selected.includes(paper.id);
                const byline = [paper.authors[0], paper.year].filter(Boolean).join(" · ");
                return (
                  <button
                    key={paper.id}
                    type="button"
                    onClick={() => toggle(paper.id)}
                    aria-pressed={isSelected}
                    disabled={!isSelected && selected.length >= MAX_PAPERS}
                    className={cn(
                      "flex items-start gap-2 rounded-md px-2 py-2 text-left transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-40",
                      isSelected && "bg-verified/10",
                    )}
                  >
                    {isSelected ? (
                      <CheckCircle size={16} weight="fill" className="mt-0.5 shrink-0 text-verified" />
                    ) : (
                      <Circle size={16} weight="regular" className="mt-0.5 shrink-0 text-mist" />
                    )}
                    <span className="min-w-0">
                      <span className="block truncate text-sm text-ink">{paper.title ?? "Untitled paper"}</span>
                      {byline && <span className="block text-xs text-mist">{byline}</span>}
                    </span>
                  </button>
                );
              })}
            </div>
          </ScrollArea>
        )}

        <Input
          value={focus}
          onChange={(event) => setFocus(event.target.value)}
          placeholder="Focus (optional) -- e.g. inference cost, training data"
          maxLength={500}
        />

        <DialogFooter>
          <Button
            type="button"
            onClick={submit}
            disabled={selected.length < MIN_PAPERS}
            className="w-full sm:w-auto"
          >
            {selected.length < MIN_PAPERS
              ? `Select at least ${MIN_PAPERS} papers`
              : `Compare ${selected.length} papers`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
