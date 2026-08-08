"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useConfig } from "@/hooks/use-config";
import type { ExperimentRunRequest } from "@/lib/types";
import { cn } from "@/lib/utils";

const NONE = "__none__";

function OptionGroup({
  options,
  value,
  onChange,
}: {
  options: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          onClick={() => onChange(option)}
          aria-pressed={value === option}
          className={cn(
            "rounded-full border px-3 py-1 text-xs font-medium transition-colors",
            value === option
              ? "border-verified bg-verified/15 text-verified-ink"
              : "border-line text-mist hover:text-ink",
          )}
        >
          {option === NONE ? "None" : option}
        </button>
      ))}
    </div>
  );
}

/** Launches `POST /v1/experiments/run`. Retriever/reranker/pipeline are
 * populated from `GET /v1/config`'s `available` map rather than hardcoded,
 * so a newly registered strategy shows up here without a frontend change. */
export function NewExperimentDialog({
  open,
  onOpenChange,
  onRun,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onRun: (request: ExperimentRunRequest) => void;
}) {
  const configQuery = useConfig();
  const [retriever, setRetriever] = useState<string | null>(null);
  const [reranker, setReranker] = useState(NONE);
  const [pipeline, setPipeline] = useState(NONE);
  const [k, setK] = useState("10");
  const [repeats, setRepeats] = useState("3");

  const available = configQuery.data?.available;
  const activeRetriever = retriever ?? configQuery.data?.retriever ?? available?.retrieval?.[0] ?? "";

  function handleOpenChange(next: boolean) {
    if (!next) {
      setRetriever(null);
      setReranker(NONE);
      setPipeline(NONE);
      setK("10");
      setRepeats("3");
    }
    onOpenChange(next);
  }

  function submit() {
    if (!activeRetriever) return;
    const parsedK = Number.parseInt(k, 10);
    onRun({
      retriever: activeRetriever,
      reranker: reranker === NONE ? null : reranker,
      pipeline: pipeline === NONE ? null : pipeline,
      k: Number.isFinite(parsedK) && parsedK > 0 ? parsedK : undefined,
      repeats:
        pipeline !== NONE ? Math.max(1, Number.parseInt(repeats, 10) || 1) : undefined,
    });
    handleOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>New experiment</DialogTitle>
        </DialogHeader>

        {configQuery.isLoading || !available ? (
          <div className="flex flex-col gap-2 py-1">
            {[0, 1].map((i) => (
              <div key={i} className="h-8 animate-pulse rounded-md bg-muted" />
            ))}
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <Label>Retriever</Label>
              <OptionGroup
                options={available.retrieval ?? []}
                value={activeRetriever}
                onChange={setRetriever}
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <Label>Reranker</Label>
              <OptionGroup
                options={[NONE, ...(available.reranking ?? [])]}
                value={reranker}
                onChange={setReranker}
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <Label>Pipeline</Label>
              <OptionGroup
                options={[NONE, ...(available.pipeline ?? [])]}
                value={pipeline}
                onChange={setPipeline}
              />
              <p className="text-xs text-mist">
                {pipeline === NONE
                  ? "Retrieval only -- Recall, Precision, MRR, nDCG."
                  : "Also scores Faithfulness, Answer Relevance, and latency over repeated runs."}
              </p>
            </div>

            <div className="flex gap-4">
              <div className="flex flex-1 flex-col gap-1.5">
                <Label htmlFor="experiment-k">Depth (k)</Label>
                <Input id="experiment-k" type="number" min={1} value={k} onChange={(e) => setK(e.target.value)} />
              </div>
              {pipeline !== NONE && (
                <div className="flex flex-1 flex-col gap-1.5">
                  <Label htmlFor="experiment-repeats">Repeats</Label>
                  <Input
                    id="experiment-repeats"
                    type="number"
                    min={1}
                    value={repeats}
                    onChange={(e) => setRepeats(e.target.value)}
                  />
                </div>
              )}
            </div>
          </div>
        )}

        <DialogFooter>
          <Button type="button" onClick={submit} disabled={!activeRetriever} className="w-full sm:w-auto">
            Run experiment
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
