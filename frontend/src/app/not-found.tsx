import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="flex min-h-dvh flex-1 flex-col items-center justify-center gap-4 bg-paper px-6 text-center">
      <p className="font-mono text-sm text-verified">404</p>
      <h1 className="font-wordmark text-2xl font-semibold text-ink">No such page</h1>
      <p className="max-w-sm text-sm leading-relaxed text-mist">
        The workspace has three sections: asking questions, evaluation experiments, and the active
        system configuration.
      </p>
      <div className="mt-2 flex flex-wrap items-center justify-center gap-2">
        <Button render={<Link href="/app" />} nativeButton={false}>
          Ask your papers
        </Button>
        <Button variant="outline" render={<Link href="/" />} nativeButton={false}>
          Home
        </Button>
      </div>
    </div>
  );
}
