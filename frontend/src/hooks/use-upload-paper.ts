"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { uploadPaper } from "@/lib/api/papers";
import { papersQueryKey } from "./use-papers";

export function useUploadPaper() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => uploadPaper(file),
    onSuccess: () => {
      // A queued upload doesn't have a paper row yet, but the list is worth
      // a refresh regardless -- a duplicate upload resolves to an existing
      // paper immediately, with no job to poll.
      void queryClient.invalidateQueries({ queryKey: papersQueryKey });
    },
  });
}
