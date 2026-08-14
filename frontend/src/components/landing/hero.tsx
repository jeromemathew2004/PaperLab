"use client";

import Link from "next/link";
import { motion, type Variants } from "motion/react";
import { Button } from "@/components/ui/button";
import { ArrowRight, CaretDown } from "@phosphor-icons/react";
import { CitationTrace } from "./citation-trace";
import { SITE } from "@/lib/site";

const container: Variants = {
  hidden: {},
  show: {
    transition: { staggerChildren: 0.09, delayChildren: 0.05 },
  },
};

const item: Variants = {
  hidden: { opacity: 0, y: 14 },
  show: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.55, ease: [0.16, 1, 0.3, 1] },
  },
};

export function Hero() {
  return (
    <motion.section
      variants={container}
      initial="hidden"
      animate="show"
      className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-14 px-6 pt-16 pb-20 lg:grid-cols-2 lg:gap-16 lg:pt-24"
    >
      <div className="text-center lg:text-left">
        <motion.h1
          variants={item}
          className="font-wordmark text-4xl font-semibold tracking-[-0.01em] text-ink sm:text-5xl lg:text-6xl lg:leading-[1.08]"
        >
          Built for reading papers carefully,{" "}
          <span className="text-verified italic">not skimming</span> them
        </motion.h1>
        <motion.p
          variants={item}
          className="mx-auto mt-5 max-w-[46ch] text-lg leading-relaxed text-mist lg:mx-0"
        >
          Upload a paper, ask a question, and get an answer that cites the
          exact passage behind every claim.
        </motion.p>
        <motion.div
          variants={item}
          className="mt-8 flex flex-wrap items-center justify-center gap-x-3 gap-y-3 lg:justify-start"
        >
          <Button
            render={<Link href="/app" />}
            nativeButton={false}
            size="lg"
            className="h-11 px-5 text-[15px]"
          >
            {SITE.ctaLabel}
            <ArrowRight size={16} weight="bold" />
          </Button>
          <Button
            render={<Link href="#how-it-works" />}
            nativeButton={false}
            variant="outline"
            size="lg"
            className="h-11 gap-2 px-5 text-[15px]"
          >
            {/* A caret, not a play triangle: this scrolls to a section on
                the same page, and a play button promises a video. */}
            <CaretDown size={12} weight="bold" />
            See how it works
          </Button>
        </motion.div>
      </div>

      <motion.div variants={item} className="w-full">
        <CitationTrace delay={0.35} />
      </motion.div>
    </motion.section>
  );
}
