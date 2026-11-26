"use client";

import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { papersQueryKey } from "./use-papers";
import { useUploadPaper } from "./use-upload-paper";

const PDF_TYPE = "application/pdf";

interface UploadJobsContextValue {
  activeJobIds: string[];
  startUpload: (file: File) => void;
  settleJob: (jobId: string, succeeded: boolean) => void;
  isUploading: boolean;
}

const UploadJobsContext = createContext<UploadJobsContextValue | null>(null);

/** Tracks in-flight paper uploads, shared between every place a file can be
 * dropped or picked -- the sidebar's own button, the composer's "+" button,
 * and drag-and-drop onto the composer. One shared list means an upload
 * started from any of them shows the same progress row in the sidebar. */
export function UploadJobsProvider({ children }: { children: ReactNode }) {
  const [activeJobIds, setActiveJobIds] = useState<string[]>([]);
  const queryClient = useQueryClient();
  const uploadPaper = useUploadPaper();

  const startUpload = useCallback(
    (file: File) => {
      if (file.type !== PDF_TYPE) {
        toast.error("Only PDF files can be uploaded.");
        return;
      }
      uploadPaper.mutate(file, {
        onSuccess: (response) => {
          setActiveJobIds((prev) => [...prev, response.job_id]);
          if (response.duplicate) {
            toast.info(`"${response.filename}" is already indexed.`);
          }
        },
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : "Could not upload the paper.");
        },
      });
    },
    [uploadPaper],
  );

  const settleJob = useCallback(
    (jobId: string, succeeded: boolean) => {
      setActiveJobIds((prev) => prev.filter((id) => id !== jobId));
      if (succeeded) {
        void queryClient.invalidateQueries({ queryKey: papersQueryKey });
      }
    },
    [queryClient],
  );

  return (
    <UploadJobsContext.Provider
      value={{ activeJobIds, startUpload, settleJob, isUploading: uploadPaper.isPending }}
    >
      {children}
    </UploadJobsContext.Provider>
  );
}

export function useUploadJobs(): UploadJobsContextValue {
  const context = useContext(UploadJobsContext);
  if (!context) {
    throw new Error("useUploadJobs must be used within an UploadJobsProvider");
  }
  return context;
}
