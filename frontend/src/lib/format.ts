/** Presentation helpers shared across the paper, citation and evaluation
 * surfaces. Kept here rather than duplicated per component so a paper reads
 * the same way in the sidebar, a citation, a review and a comparison -- the
 * inconsistency is what a reader notices, not the formatting itself. */

import type { SectionKind } from "@/lib/types";

export const SECTION_LABELS: Record<SectionKind, string> = {
  front_matter: "Front matter",
  abstract: "Abstract",
  introduction: "Introduction",
  related_work: "Related work",
  methodology: "Methodology",
  results: "Results",
  discussion: "Discussion",
  conclusion: "Conclusion",
  references: "References",
  appendix: "Appendix",
  acknowledgements: "Acknowledgements",
  other: "Other",
};

export function sectionLabel(section: SectionKind | string): string {
  return SECTION_LABELS[section as SectionKind] ?? "Other";
}

/** "Vaswani et al." / "Vaswani" / null. Deliberately first-author-only: a
 * sidebar row and a citation header both have one line to spend, and the
 * full author list is on the paper's own detail panel. */
export function byline(authors: readonly string[]): string | null {
  if (authors.length === 0) return null;
  return authors.length > 1 ? `${authors[0]} et al.` : authors[0];
}

/** The one-line identification under a paper title: author, year, and
 * whatever else the caller considers worth the space. Empty parts drop out
 * rather than leaving stray separators. */
export function metaLine(...parts: (string | number | null | undefined | false)[]): string {
  return parts.filter(Boolean).join(" · ");
}

/** A file checksum, shortened for display. Full SHA-256 is 64 characters of
 * noise; the first eight identify a paper unambiguously in any real library
 * and fit on one line beside its title. */
export function shortChecksum(checksum: string): string {
  return checksum.slice(0, 8);
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

/** A short, absolute date for list rows, where a full timestamp is more
 * precision than the row can carry. */
export function formatShortDate(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}
