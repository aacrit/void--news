"use client";

import type { DisputedClaim } from "../lib/types";
import { summaryParagraphs } from "../lib/summaryParagraphs";
import { findDisputeMatches, markRange } from "./SummaryWithContradictions";
import { withheldSummaryLine } from "../lib/summaryHygiene";
import SourceExcerpt from "./SourceExcerpt";
import { excerptView } from "../lib/excerpt";

/* ---------------------------------------------------------------------------
   DeepDiveSummary: "The Story", set as a lede and paragraphs at a reading
   measure, with disputed claims marked. One component for the three Deep Dive
   shells, which each printed the summary as a single <p> (audit 2026-09-26,
   finding 7). The split never changes the text (lib/summaryParagraphs.ts) and
   never cuts a disputed-claim mark across two paragraphs.
   --------------------------------------------------------------------------- */

export default function DeepDiveSummary({
  summary,
  disputed,
  withheld,
  sourceCount = 0,
  summaryKind,
  excerptOutlet,
}: {
  summary: string;
  disputed?: DisputedClaim[];
  /** The CSAM gate blanked the summary on purpose: say so, once. */
  withheld?: boolean;
  sourceCount?: number;
  /** CEO 2026-12-17: an excerpt is one source's sentence, printed as that
   *  outlet's words, never as Void's story (lib/excerpt.ts). */
  summaryKind?: "excerpt" | "headline_only";
  excerptOutlet?: string;
}) {
  if (excerptView({ summary, summaryKind, excerptOutlet })) {
    return (
      <div className="dd-summary">
        <p className="dd-summary__lede source-excerpt">
          <SourceExcerpt summary={summary} summaryKind={summaryKind} excerptOutlet={excerptOutlet} />
        </p>
      </div>
    );
  }
  if (withheld && !summary?.trim()) {
    return (
      <div className="dd-summary">
        <p className="dd-summary__withheld">{withheldSummaryLine(sourceCount)}</p>
      </div>
    );
  }
  const matches = findDisputeMatches(summary, disputed);
  const { paragraphs, offsets } = summaryParagraphs(
    summary,
    matches.map((m) => ({ start: m.start, end: m.end })),
  );
  return (
    <div className="dd-summary">
      {paragraphs.map((p, i) => {
        const from = offsets[i];
        const to = from + p.length;
        return (
          <p key={i} className={i === 0 ? "dd-summary__lede" : undefined}>
            {markRange(summary, matches, from, to, `${i}-`)}
          </p>
        );
      })}
    </div>
  );
}
