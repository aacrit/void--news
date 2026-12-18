/* ---------------------------------------------------------------------------
   The attributed excerpt (CEO 2026-12-17).

   When the summary quota runs out, a card can carry no summary Void wrote.
   The pipeline then gives it ONE verbatim sentence from ONE source article,
   at most 30 words, with the outlet named (pipeline/editorial/excerpt.py),
   carried as `summary_kind: "excerpt"` and `excerpt_outlet` in the data. It
   is the outlet's sentence, so every surface prints it as a quotation from
   that outlet ("From Reuters", the sentence in quotation marks) and never as
   Void's summary. Without an outlet it is not printed at all.

   Pure, so frontend/test/summary-paragraphs.test.mjs can test it.
   --------------------------------------------------------------------------- */

export const EXCERPT_MAX_WORDS = 30;

export interface ExcerptView {
  /** "From <Outlet>" */
  from: string;
  outlet: string;
  /** The sentence, verbatim, without quotation marks. */
  text: string;
  /** The sentence inside typographic quotation marks. */
  quoted: string;
}

interface ExcerptFields {
  summary?: string | null;
  summaryKind?: string | null;
  excerptOutlet?: string | null;
}

/** The excerpt to print, or null when the story is not an attributed excerpt
 *  (a written summary, headline only, or an excerpt missing its outlet or its
 *  sentence: an unattributed source sentence is never printed). */
export function excerptView(story: ExcerptFields | null | undefined): ExcerptView | null {
  if (!story || story.summaryKind !== "excerpt") return null;
  const text = (story.summary ?? "").trim();
  const outlet = (story.excerptOutlet ?? "").trim();
  if (!text || !outlet) return null;
  if ((text.match(/\S+/g) ?? []).length > EXCERPT_MAX_WORDS) return null;
  return { from: `From ${outlet}`, outlet, text, quoted: `\u201C${text}\u201D` };
}

/** True when the card's summary is not Void's own words (an excerpt or
 *  headline only), so a surface must not present it as Void's summary. */
export function summaryIsNotVoids(story: ExcerptFields | null | undefined): boolean {
  return story?.summaryKind === "excerpt" || story?.summaryKind === "headline_only";
}

/** The story fields for a mapped feed row: read from the data, never parsed
 *  out of the text. A rule-based row that is not a valid excerpt prints as
 *  headline only, whatever text it carries. */
export function excerptFieldsFromRow(row: {
  summary_tier?: unknown;
  summary_kind?: unknown;
  excerpt_outlet?: unknown;
  summary?: unknown;
}): { summaryKind?: "excerpt" | "headline_only"; excerptOutlet?: string; summary?: string } {
  if (row.summary_tier !== "rule_based") return {};
  const summary = typeof row.summary === "string" ? row.summary.trim() : "";
  const outlet = typeof row.excerpt_outlet === "string" ? row.excerpt_outlet.trim() : "";
  if (row.summary_kind === "excerpt"
      && excerptView({ summary, summaryKind: "excerpt", excerptOutlet: outlet })) {
    return { summaryKind: "excerpt", excerptOutlet: outlet, summary };
  }
  return { summaryKind: "headline_only", summary: "" };
}
