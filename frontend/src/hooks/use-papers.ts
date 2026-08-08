"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { deletePaper, listPapers, reindexPaper } from "@/lib/api/papers";

export const papersQueryKey = ["papers"] as const;

export function usePapers(params: { limit?: number; offset?: number } = {}) {
  return useQuery({
    queryKey: [...papersQueryKey, params],
    queryFn: () => listPapers(params),
  });
}

export function useDeletePaper() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (paperId: string) => deletePaper(paperId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: papersQueryKey });
    },
  });
}

export function useReindexPaper() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (paperId: string) => reindexPaper(paperId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: papersQueryKey });
    },
  });
}
