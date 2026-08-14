"use client";

import type { Citation, ComparisonPayload } from "@/lib/types";
import {
  BulletSection,
  ContributionTable,
  DocumentHeader,
  ProseSection,
  ReferenceList,
} from "./research-document";

/** A generated paper comparison. Agreements and disagreements come before
 * the per-dimension prose deliberately: "where do these papers actually
 * differ" is the question a comparison is opened to answer, and burying it
 * under three paragraphs of methods makes the reader do the diffing the
 * comparison was supposed to do for them. */
export function CompareDocument({
  comparison,
  onSelectCitation,
}: {
  comparison: ComparisonPayload;
  onSelectCitation: (citation: Citation) => void;
}) {
  return (
    <article>
      <DocumentHeader
        label="Paper comparison"
        question={comparison.focus}
        partial={comparison.partial}
        critique={comparison.critique}
      />

      <ProseSection
        title="Overview"
        text={comparison.overview}
        citations={comparison.citations}
        onSelectCitation={onSelectCitation}
      />

      <BulletSection
        title="Where they disagree"
        items={comparison.disagreements}
        citations={comparison.citations}
        onSelectCitation={onSelectCitation}
      />

      <BulletSection
        title="Where they agree"
        items={comparison.agreements}
        citations={comparison.citations}
        onSelectCitation={onSelectCitation}
      />

      <ProseSection
        title="Methods"
        text={comparison.methods}
        citations={comparison.citations}
        onSelectCitation={onSelectCitation}
      />

      <ProseSection
        title="Results"
        text={comparison.results}
        citations={comparison.citations}
        onSelectCitation={onSelectCitation}
      />

      <ProseSection
        title="Conclusions"
        text={comparison.conclusions}
        citations={comparison.citations}
        onSelectCitation={onSelectCitation}
      />

      <ContributionTable title="Papers compared" papers={comparison.papers} />

      <ReferenceList citations={comparison.citations} onSelectCitation={onSelectCitation} />
    </article>
  );
}
