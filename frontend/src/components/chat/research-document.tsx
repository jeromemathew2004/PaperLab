"use client";

import type { ReactNode } from "react";
import { CheckCircle, WarningCircle } from "@phosphor-icons/react";
import { usePaperByChecksum } from "@/hooks/use-papers";
import { byline, metaLine, sectionLabel, shortChecksum } from "@/lib/format";
import type { Citation, Critique, PaperContribution } from "@/lib/types";
import { MessageText } from "./message-text";

/** The building blocks a literature review and a paper comparison both use.
 * They are the same document genre -- a synthesis with a stated scope, a
 * declared set of papers, a body, and citations back to passages -- and were
 * previously two copies of the same markup drifting independently. */

export function DocumentSection({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="mt-7 first:mt-0">
      <h3 className="font-heading text-sm font-semibold tracking-wide text-ink uppercase">
        {title}
      </h3>
      <div className="mt-2.5">{children}</div>
    </section>
  );
}

/** The document's scope line: what was asked, above everything derived from
 * it. A synthesis read without its question is unevaluable -- "the papers
 * disagree" means nothing until you know disagree *about what*. */
export function DocumentHeader({
  label,
  question,
  partial,
  critique,
}: {
  label: string;
  question: string;
  partial: boolean;
  critique: Critique | null;
}) {
  return (
    <header>
      <p className="text-xs font-medium tracking-wide text-mist uppercase">{label}</p>
      <h2 className="mt-1 font-wordmark text-xl leading-snug font-semibold text-ink">
        {question}
      </h2>

      {partial && (
        <p className="mt-3 rounded-lg border border-line bg-muted/50 px-3 py-2 text-xs leading-relaxed text-mist">
          Partial result — the run hit its budget before covering every paper. What follows is
          sound for the papers listed below, but is not a complete survey of the library.
        </p>
      )}

      {critique && !critique.supported && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-flag/30 bg-flag/5 px-3 py-2">
          <WarningCircle size={14} weight="regular" className="mt-0.5 shrink-0 text-flag" />
          <div className="text-xs leading-relaxed text-flag">
            <p className="font-medium">A critique pass could not verify every claim.</p>
            {critique.unsupported_claims.length > 0 && (
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {critique.unsupported_claims.slice(0, 3).map((claim, index) => (
                  <li key={index}>{claim}</li>
                ))}
              </ul>
            )}
            {critique.invented_markers.length > 0 && (
              <p className="mt-1">
                Citation marker{critique.invented_markers.length === 1 ? "" : "s"}{" "}
                {critique.invented_markers.join(", ")} did not resolve to a retrieved passage.
              </p>
            )}
          </div>
        </div>
      )}

      {critique?.supported && (
        <p className="mt-3 inline-flex items-center gap-1.5 text-xs text-verified-ink">
          <CheckCircle size={13} weight="fill" className="text-verified" />
          Every claim was checked against the cited passages.
        </p>
      )}
    </header>
  );
}

export function BulletSection({
  title,
  items,
  citations,
  onSelectCitation,
}: {
  title: string;
  items: string[];
  citations: Citation[];
  onSelectCitation: (citation: Citation) => void;
}) {
  if (items.length === 0) return null;
  return (
    <DocumentSection title={title}>
      <ul className="flex list-disc flex-col gap-2 pl-5 marker:text-mist">
        {items.map((item, index) => (
          <li key={index}>
            <MessageText text={item} citations={citations} onSelectCitation={onSelectCitation} />
          </li>
        ))}
      </ul>
    </DocumentSection>
  );
}

export function ProseSection({
  title,
  text,
  citations,
  onSelectCitation,
}: {
  title: string;
  text: string;
  citations: Citation[];
  onSelectCitation: (citation: Citation) => void;
}) {
  if (!text?.trim()) return null;
  return (
    <DocumentSection title={title}>
      <MessageText text={text} citations={citations} onSelectCitation={onSelectCitation} />
    </DocumentSection>
  );
}

/** Which papers actually contributed, and how much. `passages_used` is the
 * honest measure of a paper's weight in the synthesis: a paper that
 * contributed one passage should not read the same as one that contributed
 * twelve, and a paper the agent marked insufficient should be visibly
 * discounted rather than silently listed as a source. */
export function ContributionTable({
  title,
  papers,
}: {
  title: string;
  papers: PaperContribution[];
}) {
  return (
    <DocumentSection title={`${title} (${papers.length})`}>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[26rem] border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-line text-xs text-mist">
              <th scope="col" className="py-1.5 pr-3 font-medium">
                Paper
              </th>
              <th scope="col" className="py-1.5 pr-3 font-medium whitespace-nowrap">
                Year
              </th>
              <th scope="col" className="py-1.5 font-medium whitespace-nowrap">
                Passages
              </th>
            </tr>
          </thead>
          <tbody>
            {papers.map((paper) => (
              <tr key={paper.checksum} className="border-b border-line/60 align-top last:border-0">
                <td className="py-2 pr-3">
                  <span className="block leading-snug text-ink">
                    {paper.title ?? "Untitled paper"}
                  </span>
                  <span className="block text-xs text-mist">
                    {metaLine(byline(paper.authors), shortChecksum(paper.checksum))}
                  </span>
                  {paper.error && <span className="block text-xs text-flag">{paper.error}</span>}
                </td>
                <td className="py-2 pr-3 text-mist tabular-nums">{paper.year ?? "—"}</td>
                <td className="py-2 tabular-nums">
                  <span className={paper.sufficient ? "text-ink" : "text-mist"}>
                    {paper.passages_used}
                  </span>
                  {!paper.sufficient && (
                    <span className="block text-xs text-mist">limited coverage</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </DocumentSection>
  );
}

/** The reference list. A synthesis whose markers cannot be resolved to a
 * page in a named paper is an assertion, not a citation -- so the document
 * ends the way a paper does, with every marker spelled out. */
export function ReferenceList({
  citations,
  onSelectCitation,
}: {
  citations: Citation[];
  onSelectCitation: (citation: Citation) => void;
}) {
  const paperFor = usePaperByChecksum();
  if (citations.length === 0) return null;

  const ordered = [...citations].sort((a, b) => a.marker - b.marker);

  return (
    <DocumentSection title={`Citations (${ordered.length})`}>
      <ol className="flex list-none flex-col gap-1.5">
        {ordered.map((citation) => {
          const paper = paperFor(citation.document_checksum);
          return (
            <li key={`${citation.marker}-${citation.chunk_id}`}>
              <button
                type="button"
                onClick={() => onSelectCitation(citation)}
                className="flex w-full items-baseline gap-2 rounded px-1 py-0.5 text-left text-sm transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-verified focus-visible:outline-none"
              >
                <span className="w-6 shrink-0 font-mono text-xs text-verified">
                  [{citation.marker}]
                </span>
                <span className="min-w-0 flex-1 text-ink">
                  {paper?.title ?? `Paper ${shortChecksum(citation.document_checksum)}`}
                  <span className="text-mist">
                    {" "}
                    — {sectionLabel(citation.section)}, p. {citation.page_number}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </DocumentSection>
  );
}
