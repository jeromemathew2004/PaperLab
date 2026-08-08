import { FileText, WarningCircle } from "@phosphor-icons/react";
import type { Citation, LiteratureReviewPayload } from "@/lib/types";
import { MessageText } from "./message-text";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mt-6 first:mt-0">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      <div className="mt-2">{children}</div>
    </div>
  );
}

export function ReviewDocument({
  review,
  onSelectCitation,
}: {
  review: LiteratureReviewPayload;
  onSelectCitation: (citation: Citation) => void;
}) {
  return (
    <div>
      <p className="text-sm text-mist">{review.topic}</p>

      {review.critique && !review.critique.supported && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-flag/30 bg-flag/5 px-3 py-2">
          <WarningCircle size={14} weight="regular" className="mt-0.5 shrink-0 text-flag" />
          <p className="text-xs leading-relaxed text-flag">
            Some claims in this review could not be fully verified against the source passages.
          </p>
        </div>
      )}

      <Section title="Summary">
        <MessageText text={review.summary} citations={review.citations} onSelectCitation={onSelectCitation} />
      </Section>

      {review.common_findings.length > 0 && (
        <Section title="Common findings">
          <ul className="list-disc space-y-1.5 pl-5 marker:text-mist">
            {review.common_findings.map((finding, index) => (
              <li key={index}>
                <MessageText text={finding} citations={review.citations} onSelectCitation={onSelectCitation} />
              </li>
            ))}
          </ul>
        </Section>
      )}

      {review.contradictions.length > 0 && (
        <Section title="Contradictions">
          <ul className="list-disc space-y-1.5 pl-5 marker:text-mist">
            {review.contradictions.map((item, index) => (
              <li key={index}>
                <MessageText text={item} citations={review.citations} onSelectCitation={onSelectCitation} />
              </li>
            ))}
          </ul>
        </Section>
      )}

      {review.methodology_comparison && (
        <Section title="Methodology comparison">
          <MessageText
            text={review.methodology_comparison}
            citations={review.citations}
            onSelectCitation={onSelectCitation}
          />
        </Section>
      )}

      <Section title={`Papers reviewed (${review.papers.length})`}>
        <ul className="space-y-2.5">
          {review.papers.map((paper) => {
            const byline = paper.authors[0]
              ? `${paper.authors[0]}${paper.authors.length > 1 ? " et al." : ""}`
              : null;
            const meta = [byline, paper.year, !paper.sufficient ? "limited coverage" : null, paper.error]
              .filter(Boolean)
              .join(" · ");
            return (
              <li key={paper.checksum} className="flex items-start gap-2">
                <FileText size={14} weight="regular" className="mt-0.5 shrink-0 text-mist" />
                <div className="min-w-0">
                  <p className="text-sm text-ink">{paper.title ?? "Untitled paper"}</p>
                  {meta && <p className="text-xs text-mist">{meta}</p>}
                </div>
              </li>
            );
          })}
        </ul>
      </Section>
    </div>
  );
}
