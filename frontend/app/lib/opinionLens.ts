/* ---------------------------------------------------------------------------
   opinionLens: the one name for the lens the daily Opinion is written from.

   The brief stores `opinion_lean` as "left", "center" or "right". Three
   surfaces printed it three ways (UX audit 2026-12-24, N2): the home banner
   "Conservative", /onair "Right" (a rung name on the outlet lean ladder, so
   the Opinion read as if it were placed on the roster) and the On Air panel
   the raw "right". Every surface reads this map now.

   The words are the ones the home page printed (Progressive, Pragmatic,
   Conservative). Which vocabulary the product keeps is a pending CEO
   decision; when it is made, it changes here and nowhere else. A value the
   map does not know prints nothing rather than a guess.
   --------------------------------------------------------------------------- */

const OPINION_LENS: Record<string, string> = {
  left: "Progressive",
  center: "Pragmatic",
  centre: "Pragmatic",
  right: "Conservative",
};

/** The Opinion's lens in words, or null when the brief carries none. */
export function opinionLensLabel(lean: string | null | undefined): string | null {
  return OPINION_LENS[(lean ?? "").trim().toLowerCase()] ?? null;
}
