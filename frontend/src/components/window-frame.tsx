import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * A bordered "document window": title bar (icon or status dot + mono label)
 * over content. Reserved for things that represent a real document or a
 * verified result -- not a general-purpose card, so it isn't used for
 * marketing copy that has no document behind it.
 */
export function WindowFrame({
  label,
  icon,
  tone = "neutral",
  children,
  className,
}: {
  label: ReactNode;
  icon?: ReactNode;
  tone?: "neutral" | "verified";
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "overflow-hidden rounded-xl border border-ink/12 bg-card dark:border-ink/20",
        className,
      )}
    >
      <div className="flex items-center gap-2 border-b border-ink/12 px-3 py-2 dark:border-ink/20">
        {icon ?? (
          <span
            className={cn(
              "size-1.5 rounded-full",
              tone === "verified" ? "bg-verified" : "bg-mist/50",
            )}
          />
        )}
        <span className="font-mono text-xs text-mist">{label}</span>
      </div>
      <div className="p-5">{children}</div>
    </div>
  );
}
