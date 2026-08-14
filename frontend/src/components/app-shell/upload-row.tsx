"use client";

import { useEffect } from "react";
import { Spinner, X } from "@phosphor-icons/react";
import { useJobPoll } from "@/hooks/use-job-poll";

/** A paper mid-upload, tracked by job id rather than paper id -- the row
 * doesn't exist in Postgres until parsing finishes, so the job is the only
 * stable handle from the moment the file is accepted.
 *
 * The two live states are named rather than merged into one spinner:
 * "queued" means no worker has picked it up (a worker that isn't running
 * looks exactly like this, forever, and that is worth being able to see),
 * while "indexing" means real work is happening. */
export function UploadRow({
  jobId,
  onSettled,
}: {
  jobId: string;
  onSettled: (jobId: string, succeeded: boolean) => void;
}) {
  const { data: job } = useJobPoll(jobId);

  useEffect(() => {
    if (job?.status === "succeeded") onSettled(jobId, true);
  }, [job?.status, jobId, onSettled]);

  if (!job || job.status === "succeeded") return null;

  const filename = job.detail.filename ?? "Uploading paper";

  if (job.status === "failed") {
    return (
      <div role="alert" className="flex items-center gap-2 rounded-md px-2 py-2">
        <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-flag" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm text-ink">{filename}</p>
          <p className="text-xs break-words text-flag">{job.error ?? "Something went wrong."}</p>
        </div>
        <button
          type="button"
          onClick={() => onSettled(jobId, false)}
          aria-label={`Dismiss the failed upload of ${filename}`}
          className="shrink-0 rounded p-1 text-mist hover:text-ink focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
        >
          <X size={14} weight="regular" />
        </button>
      </div>
    );
  }

  return (
    <div role="status" className="flex items-center gap-2 px-2 py-2">
      <Spinner size={12} weight="bold" aria-hidden className="shrink-0 animate-spin text-mist" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-ink">{filename}</p>
        <p className="truncate text-xs text-mist">
          {job.status === "queued"
            ? "Queued, waiting for a worker…"
            : "Parsing, chunking and embedding…"}
        </p>
      </div>
    </div>
  );
}
