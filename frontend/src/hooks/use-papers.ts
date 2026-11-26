"use client";

import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  deletePaper,
  getPaper,
  listChunks,
  listPapers,
  reindexPaper,
} from "@/lib/api/papers";
import type { PaperSummary, ReindexRequest } from "@/lib/types";

export const papersQueryKey = ["papers"] as const;

/** How long a still-indexing library waits before asking again. Ingestion is
 * tens of seconds of CPU work, so this is about showing a paper flipping to
 * "ready" promptly, not about tracking sub-second progress. */
const PROCESSING_POLL_MS = 4000;

export function usePapers(params: { limit?: number; offset?: number } = {}) {
  return useQuery({
    queryKey: [...papersQueryKey, params],
    queryFn: () => listPapers(params),
    // A paper is written as `processing` and flipped to `ready` by a worker,
    // with no event back to the browser. Without this, a reindexed paper
    // shows a pulsing "processing" dot until something else happens to
    // invalidate the list. The interval stops as soon as none are in flight.
    refetchInterval: (query) =>
      query.state.data?.items.some((paper) => paper.status === "processing")
        ? PROCESSING_POLL_MS
        : false,
  });
}

/** One paper in full -- abstract, DOI, keywords and chunk count, which the
 * list endpoint deliberately omits (`api.schemas.papers.PaperSummaryResponse`). */
export function usePaper(paperId: string | null) {
  return useQuery({
    queryKey: [...papersQueryKey, paperId, "detail"],
    queryFn: () => getPaper(paperId as string),
    enabled: paperId != null,
  });
}

/** A page of a paper's indexed chunks -- what retrieval actually searches. */
export function usePaperChunks(paperId: string | null, limit = 20) {
  return useQuery({
    queryKey: [...papersQueryKey, paperId, "chunks", limit],
    queryFn: () => listChunks(paperId as string, { limit }),
    enabled: paperId != null,
  });
}

/** Citations carry a `document_checksum`, not a paper id, because that is
 * what the vector store keys on. This resolves one to the paper it belongs
 * to using the library list already in the cache -- no extra request, and no
 * second copy of the papers state to keep in sync. */
export function usePaperByChecksum(): (checksum: string) => PaperSummary | undefined {
  const { data } = usePapers();
  const index = useMemo(
    () => new Map((data?.items ?? []).map((paper) => [paper.checksum, paper])),
    [data],
  );
  return useMemo(() => (checksum: string) => index.get(checksum), [index]);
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

/** Queues a reindex. An empty request re-parses the stored PDF and rebuilds
 * metadata, chunks and vectors -- the repair path for a paper ingested before
 * a parser fix. Passing `embedding_model` migrates the paper's chunks to that
 * model's collection instead. Both return a job to poll. */
export function useReindexPaper() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ paperId, request }: { paperId: string; request?: ReindexRequest }) =>
      reindexPaper(paperId, request),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: papersQueryKey });
    },
  });
}
