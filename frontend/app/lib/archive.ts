/* ---------------------------------------------------------------------------
   archive — build-time reader for the permanent printed archive.

   The `printed_stories` table (migration 075, PUBLIC read RLS) is a permanent,
   copyright-clean snapshot of each day's displayed top-50: title, summary, bias
   aggregates, and a compact per-source `members` list. Everything needed to
   render a full standalone Deep Dive lives in one row — NO client-side fetch on
   the /story pages.

   This module owns a SINGLE module-level fetch of the whole archive, memoized
   as a promise. generateStaticParams, the page render, generateMetadata, and
   the sitemap all `await getArchiveRows()` and read from that one in-memory
   copy, so prerendering the entire archive never becomes an N+1 Supabase call.

   Server-only + deterministic: runs at `next build` inside async server
   components. No "use client", no React, no Date.now()/new Date() in the mapped
   output (timestamps are passed through as raw ISO strings and formatted at the
   render boundary). Same rows in, same Story out.
   --------------------------------------------------------------------------- */

import { readFileSync } from "fs";
import { join } from "path";
import { readArchiveRows } from "./archiveStore";
import {
  parseBiasDiversity,
  mapClustersToStories,
} from "./feedMapping";
import type { Story, StorySource, ClaimConsensus } from "./types";
import type { DeepDiveSpectrumSource } from "../components/DeepDiveSpectrum";

/* ── Row shape (subset of printed_stories we render) ───────────────────── */

/** One archived source inside `printed_stories.members`. Written by the
 *  pipeline's print_archive.py step 8f. `lean`/`rigor`/`confidence` may be null
 *  when a member article was never bias-scored. */
export interface PrintedMember {
  source_id?: string | null;
  source_name?: string | null;
  tier?: string | null;
  lean?: number | null;
  rigor?: number | null;
  confidence?: number | null;
  url?: string | null;
  published_at?: string | null;
  is_wire_copy?: boolean | null;
  /** The engine did not measure this article's lean; its stored value is the
   *  50 default, so the archived spectrum withholds its pin exactly as the
   *  live one does. Absent on rows archived before 2026-09-21. */
  lean_unscored?: boolean | null;
}

export interface PrintedStoryRow {
  id: string;
  printed_on: string;
  edition_position: number;
  source_cluster_id: string;
  title: string;
  summary: string | null;
  category: string | null;
  content_type: string | null;
  story_type: string | null;
  editorial_importance: number | null;
  summary_tier: string | null;
  /** CEO 2026-12-17: "excerpt" | "headline_only" on a rule-based row
   *  (lib/excerpt.ts); absent on a written one. */
  summary_kind?: string | null;
  excerpt_outlet?: string | null;
  rank_world: number;
  headline_rank: number | null;
  source_count: number;
  divergence_score: number | null;
  first_published: string | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  consensus_points: any;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  divergence_points: any;
  claim_consensus: ClaimConsensus | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  bias_diversity: any;
  members: PrintedMember[] | null;
  member_count: number;
  /** Published corrections to this row, written by the export
   *  (pipeline/editorial/corrections.py). Absent on an uncorrected row. */
  corrections?: { date: string; product?: string; notice: string }[] | null;
  /** The date the export's archive repair removed a sentence from another
   *  story (E-16). Absent on a row that needed none. */
  auto_corrected?: string | null;
  story_thread_id: string | null;
  continues_printed_id: string | null;
}

/* ── Module-level memoized fetch ───────────────────────────────────────── */

let _rowsPromise: Promise<PrintedStoryRow[]> | null = null;

/**
 * Fetch EVERY printed_stories row exactly once per build process, paginating
 * past PostgREST's 1,000-row response cap. Memoized: repeat callers share the
 * same in-memory array (generateStaticParams / page / metadata / sitemap).
 *
 * An empty or unavailable archive resolves to [] — the /story route then
 * builds zero pages (generateStaticParams returns []). It NEVER throws: an
 * empty archive is a normal pre-first-run state, not a build failure (distinct
 * from the front page's fail-loud, which guards the live feed).
 */
export function getArchiveRows(): Promise<PrintedStoryRow[]> {
  if (_rowsPromise) return _rowsPromise;
  _rowsPromise = (async () => {
    // Static export (2026-08-30 Cloudflare migration): the permanent archive is
    // emitted by the pipeline as monthly shards under build-data/archive/
    // (2026-12-27; it was one archive.json, and a paginated Supabase read
    // before that). Read it whole once through lib/archiveStore; callers share
    // this in-memory copy. An unavailable archive resolves to [] (no /story
    // pages), never throws.
    try {
      return readArchiveRows<PrintedStoryRow>(join(process.cwd(), "build-data"));
    } catch (e) {
      console.warn(
        `[archive] build-data/archive/ unavailable at build time (${e}); no /story pages will be generated.`,
      );
      return [];
    }
  })();
  return _rowsPromise;
}

/** Look up a single archived row by its permalink id (reads the shared cache). */
export async function getArchiveRowById(
  id: string,
): Promise<PrintedStoryRow | null> {
  const rows = await getArchiveRows();
  return rows.find((r) => r.id === id) ?? null;
}

/* ── The story permalink ───────────────────────────────────────────────────
   ONE construction, used by the archive mapper, the sitemap and the standalone
   page. The pipeline writes the same shape into archiveMap.json (export_static)
   and the served-output gate asserts it (S-01), so a change here has to be made
   in exactly two places rather than the six it used to live in.

   getLatestPermalinkMap was deleted 2026-09-07: it built the same map a second
   way, from the archive rows rather than from archiveMap.json, and had no
   caller left after serverFeed moved to the emitted map.                    ── */

export function storyHref(printedStoryId: string): string {
  return `/story/${printedStoryId}/`;
}

/* ── Row -> Story mapping (reuses the shared feed mapping) ─────────────── */

const TIER_VALUES = new Set(["us_major", "international", "independent"]);

function normalizeTier(tier: string | null | undefined): StorySource["tier"] {
  return tier && TIER_VALUES.has(tier)
    ? (tier as StorySource["tier"])
    : "independent"; // never fabricate a higher tier — unknown -> Independent
}

/**
 * Map a printed_stories row to the `Story` the Deep Dive content components
 * expect. Reuses `mapClustersToStories` by shaping the archive row into the
 * synthetic story_clusters row that mapping already understands (bias_diversity
 * JSONB, consensus/divergence points, claim_consensus). The Story.id is the
 * PERMANENT permalink id, so Sigil rotation seeds + keys are stable.
 */
export function archiveRowToStory(row: PrintedStoryRow): Story {
  // Shape a synthetic story_clusters row for the shared mapper. Every field the
  // enriched mapping reads is present on the archive row (or safely absent).
  const syntheticCluster = {
    id: row.id,
    title: row.title,
    summary: row.summary,
    // The excerpt marking rides through the shared mapper, so a printed
    // rule-based card renders as the same attributed excerpt (or headline
    // only) on its /story/ page as it did on the front page.
    summary_tier: row.summary_tier,
    summary_kind: row.summary_kind ?? null,
    excerpt_outlet: row.excerpt_outlet ?? null,
    category: row.category,
    section: "world",
    sections: ["world"],
    importance_score: row.rank_world,
    source_count: row.source_count,
    first_published: row.first_published,
    last_updated: row.first_published,
    divergence_score: row.divergence_score,
    headline_rank: row.headline_rank,
    coverage_velocity: 0,
    bias_diversity: row.bias_diversity,
    consensus_points: row.consensus_points,
    divergence_points: row.divergence_points,
    rank_world: row.rank_world,
    claim_consensus: row.claim_consensus,
    cached_image_url: null,
    is_international: false,
  };
  const [story] = mapClustersToStories([syntheticCluster], true);
  story.permalink = storyHref(row.id);
  return story;
}

/**
 * Build the `DeepDiveSpectrumSource[]` the Bench renders, from the archive
 * `members` list. Every member with a stored lean is carried, `leanUnscored`
 * included; the Bench decides which of them get a seat. Deterministic order:
 * as stored.
 */
export function archiveMembersToSpectrumSources(
  members: PrintedMember[] | null,
): DeepDiveSpectrumSource[] {
  if (!Array.isArray(members)) return [];
  const out: DeepDiveSpectrumSource[] = [];
  for (const m of members) {
    if (typeof m.lean !== "number" || Number.isNaN(m.lean)) continue;
    const name = (m.source_name || "").trim();
    if (!name) continue;
    /* Every member, not the first per source: DeepDiveSpectrum votes one per
       OUTLET at the mean of its measured articles (lib/outletVotes.ts), the
       rule the card's histogram is counted by. Keeping the first row here
       placed an outlet wherever its first article happened to sit. */
    const url = m.url || "#";
    out.push({
      name,
      articleUrl: url,
      sourceUrl: url,
      tier: normalizeTier(m.tier),
      politicalLean: m.lean,
      factualRigor: typeof m.rigor === "number" ? m.rigor : undefined,
      confidence: typeof m.confidence === "number" ? m.confidence : undefined,
      /* Carried, not dropped. An unmeasured lean is stored as 50, so the
         Bench must not seat it in the centre column; but the source really did
         cover the story, and the Bench counts what it is holding back out
         loud. Until 2026-09-21 this row was discarded here, so the archived
         page silently reported a smaller roster than the live one. */
      leanUnscored: m.lean_unscored === true,
    });
  }
  return out;
}

/**
 * Build `StorySource[]` from the archive members. Same source-lean data as the
 * spectrum, in the shape the shared source components (CoverageList) consume.
 */
export function archiveMembersToStorySources(
  members: PrintedMember[] | null,
  /** Article headlines by article URL, where the build has them (the live
   *  per-story file for a displayed story). Rows without one show the outlet. */
  titlesByUrl?: Map<string, string>,
): StorySource[] {
  if (!Array.isArray(members)) return [];
  const seen = new Set<string>();
  const out: StorySource[] = [];
  for (const m of members) {
    const name = (m.source_name || "").trim();
    if (!name) continue;
    const key = name.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    const lean = typeof m.lean === "number" && !Number.isNaN(m.lean) ? m.lean : 50;
    const rigor = typeof m.rigor === "number" ? m.rigor : 75;
    out.push({
      name,
      url: m.url || "#",
      tier: normalizeTier(m.tier),
      biasScores: {
        politicalLean: lean,
        sensationalism: 30,
        opinionFact: 25,
        factualRigor: rigor,
        framing: 40,
      },
      confidence: typeof m.confidence === "number" ? m.confidence : undefined,
      articleTitle: m.url ? titlesByUrl?.get(m.url) : undefined,
      /* Carried, not dropped: without it an unmeasured article's stored 50
         was filed under Center in the source list (audit 2026-09-26). */
      leanUnscored: m.lean_unscored === true || typeof m.lean !== "number" || Number.isNaN(m.lean),
    });
  }
  return out;
}

/** Runtime guard: does this row carry any real bias diversity data? Drives
 *  whether the Spread section (Sigil + spectrum) renders. */
export function rowHasBiasData(row: PrintedStoryRow): boolean {
  const bd = parseBiasDiversity(row.bias_diversity);
  return !!(bd && bd["avg_political_lean"] != null);
}

/* ── The stored histogram behind a capped page ───────────────────────────────
   print_archive.py kept at most 60 members per row (MEMBER_CAP, 120 since
   2026-12-25; older rows widen only on proof), so a story covered by 68
   outlets reached its shared page carrying 60 of them: the page printed "60
   sources" under a card that said 68, and its Bench was counted from the 60
   (UX audits 2026-12-20 and 12-24, F2). The page now
   prints the stored `source_count`, the list says "60 of 68 shown", and the
   Bench's columns come from the stored per-outlet histogram where one exists.

   A stored histogram is per OUTLET only from the 2026-10-02 edition: before
   that `lean_buckets` counted articles (bias_aggregation
   .compute_outlet_lean_histogram, CEO decision 3), and the printed row does
   not carry `lean_vote`. The date is the date of a decision, so it does not go
   stale. An article histogram is never drawn as an outlet count; such a page
   keeps the Bench it can count and says what it was drawn from.
   tests/test_truncation_lint.py holds the served pages to this. */
export const OUTLET_VOTE_SINCE = "2026-10-02";

const STORED_BUCKET_KEYS = ["far_left", "left", "center_left", "center", "center_right", "right", "far_right"];

/** The row's stored per-outlet lean histogram, far left to far right, or null
 *  when it has none or it counted articles. */
export function storedOutletHistogram(row: PrintedStoryRow): number[] | null {
  const bd = parseBiasDiversity(row.bias_diversity);
  const lb = bd?.["lean_buckets"] as Record<string, unknown> | undefined;
  if (!lb || typeof lb !== "object") return null;
  const perOutlet = bd?.["lean_vote"] === "outlet" || row.printed_on >= OUTLET_VOTE_SINCE;
  if (!perOutlet) return null;
  const counts = STORED_BUCKET_KEYS.map((k) => Number(lb[k]));
  return counts.every((n) => Number.isInteger(n) && n >= 0) ? counts : null;
}

let stateNamesCache: Set<string> | null = null;

/** Lower-cased names of the roster's state-affiliated outlets
 *  (`state_affiliated` in data/sources.json), read once at build time. A
 *  printed row does not carry `lean_state_outlets`, so without this the shared
 *  page seated RT or CGTN in a column that the live Deep Dive keeps them out
 *  of (CEO decision 1), and its columns could not fit the stored histogram. */
export function stateAffiliatedNames(): Set<string> {
  if (stateNamesCache) return stateNamesCache;
  try {
    const raw = JSON.parse(readFileSync(join(process.cwd(), "..", "data", "sources.json"), "utf8"));
    const rows: Array<{ name?: string; state_affiliated?: boolean }> = Array.isArray(raw) ? raw : raw.sources ?? [];
    stateNamesCache = new Set(rows.filter((r) => r.state_affiliated === true && r.name)
      .map((r) => String(r.name).trim().toLowerCase()));
  } catch {
    stateNamesCache = new Set();
  }
  return stateNamesCache;
}
