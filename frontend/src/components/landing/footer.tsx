import Link from "next/link";
import { Button } from "@/components/ui/button";
import { SITE } from "@/lib/site";

export function Footer() {
  return (
    <footer className="border-t border-line py-14">
      <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-8 px-6 sm:flex-row sm:items-center">
        <div>
          <div className="font-wordmark text-2xl font-semibold text-ink">{SITE.name}</div>
          <p className="mt-1 text-sm text-mist">Grounded answers over your own papers.</p>
        </div>
        <Button render={<Link href="/app" />} nativeButton={false} variant="outline">
          {SITE.ctaLabel}
        </Button>
      </div>
    </footer>
  );
}
