/* ==========================================================================
   film/data.ts — Canonical content for the unified About + onboarding
   experience (app/components/about/*).

   Single source of truth for the interactive beats. Numbers here are kept
   in lockstep with the real codebase (sources.json, importance_ranker).
   ========================================================================== */

/* ── Canonical source counts (data/sources.json — verified) ───────────────
   Use these everywhere instead of hard-coding, so the figures can't drift. */
import { FEED_DISPLAYED } from "../lib/feedConfig";
import { ROSTER_SOURCES, ROSTER_SOURCES_TEXT, ROSTER_COUNTRIES,
         ROSTER_US_MAJOR, ROSTER_INTERNATIONAL, ROSTER_INDEPENDENT } from "../lib/rosterConfig";

export const SOURCE_TIERS = {
  usMajor: ROSTER_US_MAJOR,
  international: ROSTER_INTERNATIONAL,
  independent: ROSTER_INDEPENDENT,
  total: ROSTER_SOURCES,
  countries: ROSTER_COUNTRIES,
} as const;

/* ── Beat 1 — "Same story, five headlines" ──────────────────────────────── */

export interface DivergentHeadline {
  /** A generic label, never a real masthead: the headlines are invented. */
  outlet: string;
  lean: string;
  /** The outlet's placement on the seven-point roster (a rung: 10, 20, 35,
   *  50, 65, 80 or 90). It drives the chip's spectrum position and colour.
   *  The headline's words do not move it (CEO decision B, 2026-11-04). */
  leanScore: number;
  headline: string;
}

/** Shown on the page beside the chips, so no reader takes them for coverage. */
export const DIVERGENT_HEADLINES_LABEL =
  "Illustration: invented headlines from invented outlets, not real coverage.";

// Invented for illustration: one event, five framings, under generic labels.
// These once sat under five real mastheads (Reuters, The Guardian, Al Jazeera,
// Fox News, New York Post) with nothing on the page saying no outlet wrote
// them, which is the defect THE FRAME was withdrawn for. Every score is a
// roster rung, because on Void an article takes its outlet's placement.
// tests/test_engine_health.py section 4c keeps roster names out of this list.
export const DIVERGENT_HEADLINES: DivergentHeadline[] = [
  {
    outlet: "Outlet A",
    lean: "Center",
    leanScore: 50,
    headline: "US and China resume trade talks amid tariff tensions",
  },
  {
    outlet: "Outlet B",
    lean: "Center-Left",
    leanScore: 35,
    headline: "Trade-war uncertainty looms as US-China negotiations resume",
  },
  {
    outlet: "Outlet C",
    lean: "Left",
    leanScore: 20,
    headline: "Global markets brace as superpowers return to the table",
  },
  {
    outlet: "Outlet D",
    lean: "Center-Right",
    leanScore: 65,
    headline: "Administration takes hard line as China trade talks restart",
  },
  {
    outlet: "Outlet E",
    lean: "Right",
    leanScore: 80,
    headline: "China comes crawling back to the negotiating table",
  },
];

/* ── Beat 2 — "The mark that shows the bias" (Learn more) ─────────────────
   Source for the optional methodology disclosure. Matches the real engine. */

export interface BiasAxis {
  name: string;
  brief: string;
  signals: string;
}

export const SIX_AXES: BiasAxis[] = [
  {
    name: "Political Lean",
    brief: "Where the outlet that published it falls left to right.",
    signals: "The outlet's placement on the seven-point roster. The article's words do not move it: tested on reports of the same event, they did no better than chance at telling left from right.",
  },
  {
    name: "Sensationalism",
    brief: "How much urgency is inflated beyond the facts.",
    signals: "Clickbait patterns, superlative density, TextBlob extremity, partisan-attack density.",
  },
  {
    name: "Opinion vs. Reporting",
    brief: "Whether it reports facts or argues a position.",
    signals: "First-person pronouns, subjectivity, attribution density, value judgments, rhetorical questions.",
  },
  {
    name: "Factual Rigor",
    brief: "How thoroughly it cites named sources and data.",
    signals: "Named sources via NER + attribution verbs, org citations, data patterns, direct quotes.",
  },
  {
    name: "Framing",
    brief: "Whether word choices nudge the reader.",
    signals: "50+ charged synonym pairs, omission detection, headline-body divergence, passive voice.",
  },
  {
    name: "Outlet Tracking",
    brief: "How each outlet covers each topic over time.",
    signals: "Per-topic per-outlet EMA with adaptive alpha, stored across pipeline runs.",
  },
];

/* ── Beat 3 — "We rank by importance, not clicks" ─────────────────────────
   The real ranker (pipeline/ranker/importance_ranker.py) uses 10 signals:
   nine weighted contributors below + a soft-news category gate (0.78x
   multiplier) as the tenth. Bias-blind by design. */

export interface RankingSignal {
  name: string;
  weight: number;
}

export const RANKING_SIGNALS: RankingSignal[] = [
  { name: "Source breadth", weight: 20 },
  { name: "Story maturity", weight: 16 },
  { name: "Tier diversity", weight: 13 },
  { name: "Consequentiality", weight: 10 },
  { name: "Institutional authority", weight: 8 },
  { name: "Factual density", weight: 8 },
  { name: "Divergence", weight: 7 },
  { name: "Perspective diversity", weight: 9 },
  { name: "Geographic impact", weight: 6 },
  { name: "Velocity", weight: 3 },
];

/** Tenth signal is a gate, not a positive weight. */
export const RANKING_GATE = "Soft-news category gate (0.78×)";
export const RANKING_SIGNAL_COUNT = 10;

/* ── Beat 4 — "Read with clarity" ────────────────────────────────────────
   Headline numbers (verified against the live codebase). */

export const NUMBERS = [
  { value: ROSTER_SOURCES_TEXT, label: "sources" },
  { value: String(ROSTER_COUNTRIES), label: "countries" },
  { value: String(FEED_DISPLAYED), label: "top stories" },
  { value: "1×", label: "a day" },
  { value: "6", label: "bias axes" },
  { value: "$0", label: "to read" },
  { value: "0", label: "accounts" },
  { value: "0", label: "tracking" },
];

/* ── Product family (page-only footer, not shown in the overlay) ──────────
   The live void suite. Paper and Games are still parked (hidden from nav,
   not production-ready) and intentionally omitted here. */

export interface ProductWorld {
  /** Plain newspaper name — the card heading (e.g. "Void News", "Weekly"). */
  name: string;
  /** Poetic subtitle, rendered italic beneath the name (e.g. "The Front Page"). */
  subtitle: string;
  desc: string;
  href: string;
  /** Brand accent for light mode ("Morning Edition"). */
  accentLight: string;
  /** Brand accent for dark mode ("Evening Edition"). */
  accentDark: string;
  /** When true, the card shows a small "Coming soon" chip. */
  comingSoon?: boolean;
  /** Tooltip text for the coming-soon chip. */
  soonNote?: string;
}

// Each product carries its own brand accent, chosen to read on both the light
// card background (~#F5F0E4) and the dark card background (~#333028).

// The products — the things you read and listen to.
export const PRODUCT_FAMILY: ProductWorld[] = [
  { name: "Void News", subtitle: "The Front Page", desc: `One daily front page. The ${FEED_DISPLAYED} stories that matter, ranked once.`, href: "/", accentLight: "#6B4423", accentDark: "#C9A88A" },
  { name: "On Air", subtitle: "The Broadcast", desc: "The daily brief, read aloud.", href: "/onair", accentLight: "#2E8B7D", accentDark: "#4DAFA0" },
];

// Transparency and feedback tools — how the work stays honest and open, not
// products in their own right.
export const TRANSPARENCY_TOOLS: ProductWorld[] = [
  { name: "Sources", subtitle: "The Spectrum", desc: `All ${ROSTER_SOURCES_TEXT} sources we read, placed on one axis.`, href: "/sources", accentLight: "#3F7A5A", accentDark: "#77B994" },
  { name: "Feedback", subtitle: "The Suggestion Box", desc: "Tell us what to build or fix.", href: "/ship", accentLight: "#BE4326", accentDark: "#D2593A" },
];

/* ── First principles (page-only footer) ─────────────────────────────────── */

export const FIRST_PRINCIPLES = [
  `A front page, not a feed. The same ${FEED_DISPLAYED} stories, in the same order, for every reader.`,
  "Political lean is the outlet's placement; sensationalism, opinion, rigor and framing read the words of a full article. No black box, no opinion.",
  "Free to read. No paywall. No account. No feed tuned to you.",
];

/* ── Beats — the 4 chapters of the unified experience ─────────────────────
   Plain, user-focused copy. Deeper detail lives behind each beat's
   "Learn more" disclosure, not in the headline layer. */

export interface Beat {
  id: "void" | "sigil" | "engine" | "verdict";
  headline: string;
  body: string;
}

export const BEATS: Beat[] = [
  {
    id: "void",
    headline: "One story. Five versions.",
    body: "The same event becomes five different stories depending on who tells it. Drag each headline to where you think its outlet sits, then reveal. On Void every rated outlet is placed on a seven-point left-right roster and its articles take that placement; their words do not move it.",
  },
  {
    id: "sigil",
    headline: "One mark reads the bias.",
    body: "Every story on Void carries this mark. The lean behind it comes from where the outlets covering the story sit on a seven-point left-right roster. The beam is the lean. The ring is how many sources cover it. When they disagree, it splits. Try it.",
  },
  {
    id: "engine",
    headline: "A front page, not a feed.",
    body: `A newspaper prints one front page, the same for everyone. So do we: the ${FEED_DISPLAYED} stories that matter most each day, chosen once by importance, never by what you click. No endless scroll, no feed tuned to you. Here is what decides the order.`,
  },
  {
    id: "verdict",
    headline: "Read with clarity.",
    body: "Broad coverage from across the spectrum, grounded in named sources, is where confidence lives. Thin coverage from one corner deserves more scrutiny. Void gives you the whole picture, measured, so you decide what to trust.",
  },
];
