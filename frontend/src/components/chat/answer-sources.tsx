"use client";

import { useMemo } from "react";
import { FileText } from "@phosphor-icons/react";
import { usePaperByChecksum } from "@/hooks/use-papers";
import { byline, metaLine, sectionLabel, shortChecksum } from "@/lib/format";
import type { Citation } from "@/lib/types";

interface SourceGroup {
  checksum: string;
  title: string;
  subtitle: string;
  citations: Citation[];
}

/** The papers behind an answer, with the markers that point into each.
 *
 * Inline chips alone answer "where did *this sentence* come from"; they never
 * answer "what did this answer read", which is the question a reader checking
 * a claim actually starts from. Grouping by paper also makes a single-source
 * answer visibly single-source -- worth knowing before trusting a synthesis. */
export function AnswerSources({
  citations,
  onSelectCitation,
}: {
  citations: Citation[];
  onSelectCitation: (citation: Citation) => void;
}) {
  const paperFor = usePaperByChecksum();

  const groups = useMemo<SourceGroup[]>(() => {
    const byChecksum = new Map<string, Citation[]>();
    for (const citation of citations) {
      const existing = byChecksum.get(citation.document_checksum);
      if (existing) existing.push(citation);
      else byChecksum.set(citation.document_checksum, [citation]);
    }
    return [...byChecksum.entries()].map(([checksum, group]) => {
      const paper = paperFor(checksum);
      return {
        checksum,
        title: paper?.title ?? `Paper ${shortChecksum(checksum)}`,
        subtitle: paper
          ? metaLine(byline(paper.authors), paper.year)
          : "not in the current library",
        citations: [...group].sort((a, b) => a.marker - b.marker),
      };
    });
  }, [citations, paperFor]);

  if (groups.length === 0) return null;

  return (
    <section aria-label="Sources for this answer" className="mt-4 border-t border-line pt-3">
      <h3 className="text-xs font-medium tracking-wide text-mist uppercase">
        Sources · {groups.length} paper{groups.length === 1 ? "" : "s"}, {citations.length}{" "}
        passage{citations.length === 1 ? "" : "s"}
      </h3>
      <ul className="mt-2.5 flex flex-col gap-2.5">
        {groups.map((group) => (
          <li key={group.checksum} className="flex items-start gap-2">
            <FileText size={14} weight="regular" className="mt-1 shrink-0 text-mist" />
            <div className="min-w-0 flex-1">
              <p className="text-sm leading-snug text-ink">{group.title}</p>
              {group.subtitle && <p className="text-xs text-mist">{group.subtitle}</p>}
              <ul className="mt-1.5 flex flex-wrap gap-1">
                {group.citations.map((citation) => (
                  <li key={citation.chunk_id + citation.marker}>
                    <button
                      type="button"
                      onClick={() => onSelectCitation(citation)}
                      className="inline-flex items-center gap-1 rounded-full border border-verified/30 bg-verified/5 px-2 py-0.5 text-[11px] text-verified-ink transition-colors hover:bg-verified/15 focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
                    >
                      <span className="font-mono font-semibold">{citation.marker}</span>
                      <span className="text-mist">·</span>
                      <span>
                        {sectionLabel(citation.section)}, p. {citation.page_number}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
