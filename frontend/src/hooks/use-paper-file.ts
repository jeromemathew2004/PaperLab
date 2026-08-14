"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchPaperFile } from "@/lib/api/papers";

/** Fetches a paper's original PDF through the authenticated API and exposes
 * it as an object URL a native `<iframe>` PDF viewer can render. The blob is
 * fetched once and cached indefinitely (a paper's file never changes after
 * upload -- it's keyed by checksum); the object URL is recreated per blob and
 * revoked on cleanup so an open viewer doesn't leak memory across papers. */
export function usePaperFileUrl(paperId: string | null) {
  const query = useQuery({
    queryKey: ["paper-file", paperId],
    queryFn: () => fetchPaperFile(paperId as string),
    enabled: paperId != null,
    staleTime: Infinity,
  });

  const [url, setUrl] = useState<string | null>(null);

  // Not derivable during render: `URL.createObjectURL` allocates a real
  // browser resource that must be paired with `revokeObjectURL` on cleanup,
  // so this is a genuine external-resource sync rather than the "effect
  // recomputing derivable state" pattern the lint rule guards against.
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!query.data) {
      setUrl(null);
      return;
    }
    const objectUrl = URL.createObjectURL(query.data);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [query.data]);
  /* eslint-enable react-hooks/set-state-in-effect */

  return { url, isLoading: query.isLoading, isError: query.isError };
}
