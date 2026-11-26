"use client";

import { useEffect } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";

/** The route-level error boundary. Without one, an uncaught render error
 * anywhere in the tree replaces the whole app with Next's default screen --
 * a blank page in production, with no way back. */
export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div className="flex min-h-dvh flex-1 flex-col items-center justify-center gap-4 bg-paper px-6 text-center">
      <h1 className="font-wordmark text-2xl font-semibold text-ink">Something broke</h1>
      <p className="max-w-sm text-sm leading-relaxed text-mist">
        This part of the interface failed to render. Nothing on the server was affected — your
        papers and their index are untouched.
      </p>
      {error.digest && <p className="font-mono text-xs text-mist">Reference: {error.digest}</p>}
      <div className="mt-2 flex flex-wrap items-center justify-center gap-2">
        <Button onClick={reset}>Try again</Button>
        <Button variant="outline" render={<Link href="/app" />} nativeButton={false}>
          Back to the workspace
        </Button>
      </div>
    </div>
  );
}
