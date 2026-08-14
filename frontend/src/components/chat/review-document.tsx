"use client";

import type { Citation, LiteratureReviewPayload } from "@/lib/types";
import {
  BulletSection,
  ContributionTable,
  DocumentHeader,
  ProseSection,
  ReferenceList,
} from "./research-document";

/** A generated literature review, laid out as the document it is: the
 * question it answers, how far the run got, the synthesis, where the corpus
 * agrees and disagrees, which papers carried it, and the references. */
export function ReviewDocument({
  review,
  onSelectCitation,
}: {
  review: LiteratureReviewPayload;
  onSelectCitation: (citation: Citation) => void;
}) {
  return (
    <article>
      <DocumentHeader
        label="Literature review"
        question={review.topic}
        partial={review.partial}
        critique={review.critique}
      />

      <ProseSection
        title="Synthesis"
        text={review.summary}
        citations={review.citations}
        onSelectCitation={onSelectCitation}
      />

      <BulletSection
        title="Common findings"
        items={review.common_findings}
        citations={review.citations}
        onSelectCitation={onSelectCitation}
      />

      <BulletSection
        title="Contradictions"
        items={review.contradictions}
        citations={review.citations}
        onSelectCitation={onSelectCitation}
      />

      <ProseSection
        title="Methodology comparison"
        text={review.methodology_comparison}
        citations={review.citations}
        onSelectCitation={onSelectCitation}
      />

      <ContributionTable title="Papers reviewed" papers={review.papers} />

      <ReferenceList citations={review.citations} onSelectCitation={onSelectCitation} />
    </article>
  );
}
