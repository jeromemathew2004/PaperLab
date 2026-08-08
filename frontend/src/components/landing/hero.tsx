"use client";

import Link from "next/link";
import { motion, type Variants } from "motion/react";
import { Button } from "@/components/ui/button";
import { ArrowRight } from "@phosphor-icons/react";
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
      className="mx-auto flex max-w-6xl flex-col items-center gap-14 px-6 pt-16 pb-20 text-center lg:pt-24"
    >
      <div className="w-full max-w-2xl">
        <motion.h1
          variants={item}
          className="text-4xl font-normal tracking-[-0.02em] text-ink sm:text-5xl lg:text-6xl lg:leading-[1.05]"
        >
          {SITE.tagline}
        </motion.h1>
        <motion.p
          variants={item}
          className="mx-auto mt-5 max-w-[46ch] text-lg leading-relaxed text-mist"
        >
          Upload a paper, ask a question, and get an answer that cites the
          exact passage behind every claim.
        </motion.p>
        <motion.div
          variants={item}
          className="mt-8 flex flex-wrap items-center justify-center gap-x-2 gap-y-3"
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
            variant="ghost"
            size="lg"
          >
            See how it works
          </Button>
        </motion.div>
      </div>

      <motion.div variants={item} className="w-full max-w-lg">
        <CitationTrace delay={0.35} />
      </motion.div>
    </motion.section>
  );
}
