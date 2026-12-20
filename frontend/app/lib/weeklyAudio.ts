/* ---------------------------------------------------------------------------
   weeklyAudio: is an issue's recording withdrawn?

   A pure reader over the corrections file (build-data/weekly-corrections.json,
   hand-maintained), shared by /audio (a server component) and the Weekly issue
   (a client component), so the two can never disagree about the same issue.

   The corrections file is the record of the withdrawal. A row may say so in
   structure (`audio: "withdrawn"`), and the one written on 2026-10-01 says so
   in its prose ("The audio edition is withdrawn"), which is read as well, so
   the page states what the correction states and nothing a hand typed beside
   it. Until 2026-10-02 /audio printed "No issue has been recorded yet" over
   an issue that had been recorded and then withdrawn (audit 2 F3).
   --------------------------------------------------------------------------- */

export interface CorrectionLike {
  week_start: string;
  corrected_on?: string;
  text: string;
  audio?: string;
}

const WITHDRAWN = /\b(audio|recording)\b[^.]*\bwithdrawn\b/i;

/** The correction that withdrew this week's recording, or null. */
export function audioWithdrawal<T extends CorrectionLike>(corrections: readonly T[], week: string): T | null {
  return (
    corrections.find(
      (c) => c.week_start === week && (c.audio === "withdrawn" || WITHDRAWN.test(c.text)),
    ) ?? null
  );
}

/** The Argument's cadence label, read from the issues (newest first), never
    typed by hand. "Sundays" while the newest issue carries a recording; once
    it does not, "Paused after <the last issue that did>". Weekly audio has not
    shipped since Issue 32 (CEO 2026-12-07: paused through the freeze), and a
    label reading "Sundays" over five silent Sundays was a claim the data
    contradicted. */
export function argumentCadence(
  issues: readonly { issue_number?: number | null; audio_url?: string | null }[],
  label: (n: number | null | undefined) => string,
): string {
  if (issues.length === 0 || issues[0].audio_url) return "Sundays";
  const last = issues.find((i) => i.audio_url);
  return last ? `Paused after ${label(last.issue_number)}` : "Paused";
}
