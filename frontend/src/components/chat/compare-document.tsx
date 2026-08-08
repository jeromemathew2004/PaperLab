import { FileText, WarningCircle } from "@phosphor-icons/react";
import type { Citation, ComparisonPayload } from "@/lib/types";
import { MessageText } from "./message-text";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mt-6 first:mt-0">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      <div className="mt-2">{children}</div>
    </div>
  );
}

export function CompareDocument({
  comparison,
  onSelectCitation,
}: {
  comparison: ComparisonPayload;
  onSelectCitation: (citation: Citation) => void;
}) {
  return (
    <div>
      <p className="text-sm text-mist">Comparing on {comparison.focus}</p>

      {comparison.critique && !comparison.critique.supported && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-flag/30 bg-flag/5 px-3 py-2">
          <WarningCircle size={14} weight="regular" className="mt-0.5 shrink-0 text-flag" />
          <p className="text-xs leading-relaxed text-flag">
            Some claims in this comparison could not be fully verified against the source passages.
          </p>
        </div>
      )}

      <Section title="Overview">
        <MessageText text={comparison.overview} citations={comparison.citations} onSelectCitation={onSelectCitation} />
      </Section>

      {comparison.methods && (
        <Section title="Methods">
          <MessageText text={comparison.methods} citations={comparison.citations} onSelectCitation={onSelectCitation} />
        </Section>
      )}

      {comparison.results && (
        <Section title="Results">
          <MessageText text={comparison.results} citations={comparison.citations} onSelectCitation={onSelectCitation} />
        </Section>
      )}

      {comparison.conclusions && (
        <Section title="Conclusions">
          <MessageText
            text={comparison.conclusions}
            citations={comparison.citations}
            onSelectCitation={onSelectCitation}
          />
        </Section>
      )}

      {comparison.agreements.length > 0 && (
        <Section title="Agreements">
          <ul className="list-disc space-y-1.5 pl-5 marker:text-mist">
            {comparison.agreements.map((item, index) => (
              <li key={index}>
                <MessageText text={item} citations={comparison.citations} onSelectCitation={onSelectCitation} />
              </li>
            ))}
          </ul>
        </Section>
      )}

      {comparison.disagreements.length > 0 && (
        <Section title="Disagreements">
          <ul className="list-disc space-y-1.5 pl-5 marker:text-mist">
            {comparison.disagreements.map((item, index) => (
              <li key={index}>
                <MessageText text={item} citations={comparison.citations} onSelectCitation={onSelectCitation} />
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title={`Papers compared (${comparison.papers.length})`}>
        <ul className="space-y-2.5">
          {comparison.papers.map((paper) => {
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
