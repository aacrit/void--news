/* ---------------------------------------------------------------------------
   standards: the record /standards prints, read from the committed data at
   BUILD time. Nothing here is fetched by the reader's browser.

   Sources (all written by the pipeline, none hand-edited):
     build-data/rigor.json          pipeline/validation/rigor.py, every run
     build-data/cuts.json           pipeline/editorial/cut_confirmed.py
     build-data/weekly-corrections.json
     ../docs/data/rigor-series.csv  one row per run, rigor.py --write
     ../pipeline/editorial/corrections.json   the corrections ledger
     ../data/roster/pair-test-scores/*.json   the political-lean pair test
     ../data/sources.json           outlet names for the pair test

   Rule 1: every number the page prints comes from one of these. A count that
   changes with time is never written into the page as a literal; it is read
   here and dated by the run it describes. The text of a cut sentence is NOT
   read out of cuts.json: the check could not stand behind it, and
   republishing it would print it again. Only the headline, the rule and the count leave this module.

   scripts/verify_sections.py ST-01..ST-06 checks the served page against the
   same files.
   --------------------------------------------------------------------------- */
import { readFileSync } from "node:fs";
import { join } from "node:path";

const FRONTEND = process.cwd();
const REPO = join(FRONTEND, "..");

function readJson<T>(path: string): T | null {
  try {
    return JSON.parse(readFileSync(path, "utf8")) as T;
  } catch {
    return null;
  }
}

/* ── The latest edition (rigor.json) ─────────────────────────────────────── */

export interface ProductTally {
  sentences: number;
  anchored: number;
  checked: number;
  anchorTypes?: string[];
  groundingRan?: boolean;
  machinePointsExcluded?: number;
}

export interface RunCuts {
  cut_sentences?: number;
  cuts_by_reason?: Record<string, number>;
  candidates?: number;
  critique_read?: number;
  dropped?: number;
}

export interface RigorRecord {
  builtAt: string;
  products: Record<string, ProductTally>;
  evidence: { shipped: number; states: Record<string, number> };
  audit: { shipped: Record<string, Record<string, number>> };
  run: { brief?: RunCuts; onair?: RunCuts; stage2?: RunCuts } | null;
  corrections: { entries: number };
  floors: Record<string, string>;
}

export function getRigor(): RigorRecord | null {
  return readJson<RigorRecord>(join(FRONTEND, "build-data", "rigor.json"));
}

/** The products in the order the page prints them, with what each is checked
 *  for. The anchor lists mirror pipeline/validation/rigor.py CARD_ANCHORS and
 *  DERIVED_ANCHORS; the row prints the record's own anchorTypes when present. */
export const PRODUCT_ROWS: { key: string; label: string; what: string }[] = [
  { key: "card_headline", label: "Story headlines", what: "story" },
  { key: "card_summary", label: "Story summaries", what: "story" },
  { key: "points", label: "Points of agreement and dispute", what: "story" },
  { key: "tldr", label: "The Brief", what: "derived" },
  { key: "opinion", label: "Opinion", what: "derived" },
  { key: "onair", label: "On Air", what: "derived" },
];

const ANCHOR_WORDS: Record<string, string> = {
  number: "numbers",
  quote: "quotations",
  name: "names",
  date: "dates",
};

/** ["number", "quote"] -> "numbers and quotations". */
export function anchorList(types: string[] | undefined): string {
  const words = (types ?? []).map((t) => ANCHOR_WORDS[t] ?? t);
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

/** ["number", "quote"] -> "number or quotation": one anchor of any type. */
export function anchorOr(types: string[] | undefined): string {
  const one: Record<string, string> = { number: "number", quote: "quotation", name: "name", date: "date" };
  const words = (types ?? []).map((t) => one[t] ?? t);
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} or ${words[words.length - 1]}`;
}

/** A share as a whole percentage, or "" when there is nothing to divide. */
export function share(part: number, whole: number): string {
  if (!whole) return "";
  return `${Math.round((100 * part) / whole)}%`;
}

/** A cut's reason class (rigor.reason_class) in plain words. */
export const REASON_WORDS: Record<string, string> = {
  number: "a number the check could not match to the sources",
  name: "a name the sources do not carry",
  date: "a date or a length of time the sources do not give",
  quotation: "a quotation not found word for word in the sources",
  "other story": "a passage about a different story",
  total: "a total the sources’ own figures do not make",
  "lifted quote": "words given to a speaker that the sources do not give them",
  hedge: "a claim resting on “reportedly” with no one named",
  "removed member": "a sentence drawn from an article that belonged to another story",
  "kill list": "a word or phrase Void does not print in its own voice, such as a claim of significance",
  other: "another of the grounding rules",
};

export function reasonRows(by: Record<string, number> | undefined): { reason: string; count: number }[] {
  return Object.entries(by ?? {})
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([k, n]) => ({ reason: REASON_WORDS[k] ?? REASON_WORDS.other, count: n }));
}

export const sumValues = (o: Record<string, number> | undefined): number =>
  Object.values(o ?? {}).reduce((a, b) => a + (Number(b) || 0), 0);

/** The floors in plain words (rigor.py docstring, F-1..F-5; F-4 is unused). */
export const FLOOR_WORDS: Record<string, string> = {
  "F-1": "No number, quotation or change of subject on a shipped story is confirmed wrong",
  "F-2": "Every shipped story has a stored record of the sources it was written from",
  "F-3": "The Brief, Opinion and On Air were checked, or say “Not yet verified”",
  "F-5": "Every published correction is applied and names the check that now catches it",
};

/* ── Sentences cut at export (cuts.json) ─────────────────────────────────── */

export interface ExportCut {
  title: string;
  sentences: number;
  points: number;
  rules: string[];
}

export interface ExportCuts {
  builtAt: string;
  cards: ExportCut[];
}

interface RawCuts {
  builtAt?: string;
  cards?: { title?: string; sentences?: { rule?: string }[]; points?: { rule?: string }[] }[];
}

/** Headline, counts and rule ids only. The cut text never leaves this function. */
export function getExportCuts(): ExportCuts | null {
  const raw = readJson<RawCuts>(join(FRONTEND, "build-data", "cuts.json"));
  if (!raw || !raw.builtAt) return null;
  const cards = (raw.cards ?? [])
    .map((c) => {
      const s = c.sentences ?? [];
      const p = c.points ?? [];
      const rules = [...new Set([...s, ...p].map((x) => x.rule ?? "").filter(Boolean))].sort();
      return { title: (c.title ?? "").trim(), sentences: s.length, points: p.length, rules };
    })
    .filter((c) => c.sentences + c.points > 0);
  return { builtAt: raw.builtAt, cards };
}

/* ── The series (docs/data/rigor-series.csv) ─────────────────────────────── */

export interface SeriesPoint {
  builtAt: string;
  t: number;
  summary: number | null;
  tldr: number | null;
  onair: number | null;
}

function ratio(row: Record<string, string>, p: string): number | null {
  const n = Number(row[`${p}_sentences`]);
  const c = Number(row[`${p}_checked`]);
  if (!Number.isFinite(n) || !Number.isFinite(c) || n <= 0) return null;
  return (100 * c) / n;
}

export function getSeries(): SeriesPoint[] {
  let text = "";
  try {
    text = readFileSync(join(REPO, "docs", "data", "rigor-series.csv"), "utf8");
  } catch {
    return [];
  }
  const lines = text.split("\n").filter((l) => l.trim());
  if (lines.length < 2) return [];
  const head = lines[0].split(",");
  const out: SeriesPoint[] = [];
  for (const line of lines.slice(1)) {
    const cells = line.split(",");
    const row: Record<string, string> = {};
    head.forEach((h, i) => (row[h] = cells[i] ?? ""));
    const t = Date.parse(row.built_at);
    if (!Number.isFinite(t)) continue;
    out.push({
      builtAt: row.built_at,
      t,
      summary: ratio(row, "card_summary"),
      tldr: ratio(row, "tldr"),
      onair: ratio(row, "onair"),
    });
  }
  return out.sort((a, b) => a.t - b.t);
}

/* ── Corrections ─────────────────────────────────────────────────────────── */

export interface Correction {
  id: string;
  product: string;
  date: string;
  gate: string;
  notice: string | null;
}

export function getCorrections(): Correction[] {
  const raw = readJson<{ corrections?: Correction[] }>(
    join(REPO, "pipeline", "editorial", "corrections.json"),
  );
  return (raw?.corrections ?? []).slice().sort((a, b) => b.date.localeCompare(a.date) || a.id.localeCompare(b.id));
}

export const PRODUCT_WORDS: Record<string, string> = {
  card: "Story card",
  deepdive: "Deep Dive",
  brief: "The Brief",
  opinion: "Opinion",
  radio: "On Air",
};

/** The check a correction names, in a reader's words: a rule id stays as it
 *  is ("E-13"); a file gate prints its function ("check_numbers"). */
export function gateLabel(gate: string): string {
  if (/^E-\d+$/.test(gate)) return gate;
  const fn = gate.split("::")[1];
  if (fn) return fn;
  const base = gate.split("/").pop() ?? gate;
  return base;
}

export interface WeeklyCorrectionGroup {
  week: string;
  count: number;
  latest: string;
}

export function getWeeklyCorrections(): WeeklyCorrectionGroup[] {
  const raw = readJson<{ week_start?: string; corrected_on?: string }[]>(
    join(FRONTEND, "build-data", "weekly-corrections.json"),
  );
  const by = new Map<string, WeeklyCorrectionGroup>();
  for (const c of raw ?? []) {
    if (!c.week_start) continue;
    const g = by.get(c.week_start) ?? { week: c.week_start, count: 0, latest: "" };
    g.count += 1;
    if ((c.corrected_on ?? "") > g.latest) g.latest = c.corrected_on ?? "";
    by.set(c.week_start, g);
  }
  return [...by.values()].sort((a, b) => b.week.localeCompare(a.week));
}

/* ── The pair test ───────────────────────────────────────────────────────── */

export interface PairTest {
  first: {
    date: string;
    pairs: number;
    auc: number;
    ci: [number, number] | null;
    proceed: number;
    stop: number;
    tabloids: { right: string; left: string; scored: number; bothAt50: number } | null;
  };
  derived: {
    date: string;
    pairs: number;
    /** Distinct word lists (raw100, furn300, ...). */
    lists: number;
    /** Scorings in all: each list is read two ways (net and balance). */
    scorings: number;
    min: number;
    max: number;
    hand: number;
  } | null;
}

const PAIR_DIR = join(REPO, "data", "roster", "pair-test-scores");

function outletName(id: string, names: Map<string, string>): string {
  return names.get(id) ?? id;
}

export function getPairTest(): PairTest | null {
  type First = {
    scored_at: string;
    thresholds: { proceed: number; stop: number };
    pooled: { scored: number; auc: number; ci95: [number, number] | null };
    pairs: Record<string, { right: string; left: string; scored: number; both_at_50: number }>;
  };
  const first = readJson<First>(join(PAIR_DIR, "2026-10-28.json"));
  if (!first?.pooled) return null;
  const derivedRaw = readJson<{ POOLED?: Record<string, { n?: number; auc?: number | null } | number> }>(
    join(PAIR_DIR, "2026-11-02-derived-auc.json"),
  );
  const sources = readJson<{ id: string; name: string }[] | { sources: { id: string; name: string }[] }>(
    join(REPO, "data", "sources.json"),
  );
  const rows = Array.isArray(sources) ? sources : sources?.sources ?? [];
  const names = new Map(rows.map((r) => [r.id, r.name]));

  const tab = first.pairs?.["uk-tabloids"];
  let derived: PairTest["derived"] = null;
  const pooled = derivedRaw?.POOLED;
  if (pooled) {
    const variants = Object.entries(pooled).filter(
      ([k, v]) => k !== "hand" && k !== "scored" && typeof v === "object" && typeof v.auc === "number",
    ) as [string, { n: number; auc: number }][];
    const hand = pooled.hand;
    if (variants.length && typeof hand === "object" && typeof hand.auc === "number") {
      const aucs = variants.map(([, v]) => v.auc);
      derived = {
        date: "2026-11-02",
        pairs: variants[0][1].n,
        lists: new Set(variants.map(([k]) => k.split(":")[0])).size,
        scorings: variants.length,
        min: Math.min(...aucs),
        max: Math.max(...aucs),
        hand: hand.auc,
      };
    }
  }
  return {
    first: {
      date: first.scored_at.slice(0, 10),
      pairs: first.pooled.scored,
      auc: first.pooled.auc,
      ci: first.pooled.ci95,
      proceed: first.thresholds.proceed,
      stop: first.thresholds.stop,
      tabloids: tab
        ? { right: outletName(tab.right, names), left: outletName(tab.left, names), scored: tab.scored, bothAt50: tab.both_at_50 }
        : null,
    },
    derived,
  };
}

/* ── Dates ───────────────────────────────────────────────────────────────── */

/** "6 December 2026" from an ISO stamp or a YYYY-MM-DD date, in UTC. */
export function longDate(iso: string): string {
  const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso}T00:00:00Z` : iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

/** "6 Dec" for chart axis labels. */
export function shortDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}
