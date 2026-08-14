import Image from "next/image";
import { cn } from "@/lib/utils";
import { SITE } from "@/lib/site";

/** The icon+wordmark lockup, shared by the landing nav and footer. `tone`
 * switches the text color for the footer's dark surface -- the icon PNG
 * itself is already theme-agnostic (color mark on a transparent ground).
 *
 * `inverted` is a literal light value, not `text-paper`: the footer is a
 * fixed dark band in both themes, so a token that flips with the theme
 * would render dark-on-dark there. */
export function Logo({
  tone = "default",
  compact = false,
  className,
}: {
  tone?: "default" | "inverted";
  /** Drops the wordmark below `sm`, leaving the icon. For the workspace
   * header, where the wordmark plus a three-item nav plus the library
   * toggle did not fit a 390px viewport and overlapped instead. */
  compact?: boolean;
  className?: string;
}) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <Image
        src="/logo-icon.png"
        alt={compact ? SITE.name : ""}
        width={26}
        height={28}
        className="h-7 w-auto shrink-0"
        priority
      />
      <span
        className={cn(
          "font-wordmark text-2xl font-semibold",
          compact && "hidden sm:inline",
          tone === "inverted" ? "text-[#eceae4]" : "text-ink",
        )}
      >
        {SITE.name}
      </span>
    </span>
  );
}
