"use client";

import { useState } from "react";
import { motion } from "motion/react";
import { FileText } from "@phosphor-icons/react";
import { WindowFrame } from "@/components/window-frame";
import { cn } from "@/lib/utils";

/**
 * The hero's signature visual: a real preview of the product's own mechanism
 * (a source passage resolving into a cited answer). The answer window
 * physically overlaps the source window -- literalizing "layered windows"
 * as the two things this product actually layers: evidence and claim.
 *
 * The citation marker is a real button: clicking it highlights the exact
 * source passage it points to, so the page's central claim -- "every
 * citation opens the source" -- is something a visitor can try, not just
 * read.
 */
export function CitationTrace({ delay = 0 }: { delay?: number }) {
  const [justClicked, setJustClicked] = useState(false);

  function handleCitationClick() {
    setJustClicked(true);
    window.setTimeout(() => setJustClicked(false), 900);
  }

  return (
    <div className="relative mx-auto w-full max-w-lg">
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, delay, ease: [0.16, 1, 0.3, 1] }}
        className="relative z-0"
      >
        <WindowFrame
          icon={<FileText size={12} weight="regular" className="text-mist" />}
          label="Attention Is All You Need · p. 3"
          className={cn(
            "transition-shadow duration-300",
            justClicked &&
              "ring-2 ring-verified ring-offset-2 ring-offset-background",
          )}
        >
          <p className="font-mono text-[13px] leading-relaxed text-foreground/80">
            An attention function maps a query and a set of key-value pairs
            to an output, computed as a{" "}
            <span
              className={cn(
                "rounded-[3px] px-2 py-1 text-verified-ink transition-colors duration-300",
                justClicked ? "bg-verified/40" : "bg-verified/15",
              )}
            >
              weighted sum of the values
            </span>
            .
          </p>
          {/* Reserved space so the Answer window's overlap covers only
              empty padding below, never the passage text itself. */}
          <div aria-hidden className="h-5" />
        </WindowFrame>
      </motion.div>

      <motion.div
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{
          duration: 0.6,
          delay: delay + 0.25,
          ease: [0.16, 1, 0.3, 1],
        }}
        className="relative z-10 -mt-9 ml-8 w-[82%]"
      >
        <WindowFrame label="Answer" tone="verified">
          <p className="text-[15px] leading-relaxed text-foreground">
            The output is a weighted sum of the values, with weights set by
            how well the query matches each key{" "}
            <button
              type="button"
              onClick={handleCitationClick}
              aria-label="Highlight the source passage this citation points to"
              className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-verified px-1 align-middle font-mono text-[11px] font-semibold text-primary-foreground transition-transform hover:scale-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-verified focus-visible:ring-offset-2 focus-visible:ring-offset-background"
            >
              1
            </button>
            .
          </p>
        </WindowFrame>
      </motion.div>
    </div>
  );
}
