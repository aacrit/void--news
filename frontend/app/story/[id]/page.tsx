import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import {
  getArchiveRows,
  getArchiveRowById,
  archiveRowToStory,
  archiveMembersToSpectrumSources,
  archiveMembersToStorySources,
  rowHasBiasData,
  storedOutletHistogram,
  stateAffiliatedNames,
  storyHref,
} from "../../lib/archive";
import { SITE_URL, OG_IMAGE, OG_IMAGE_URL } from "../../lib/siteMeta";
import StandaloneDeepDive from "../../components/StandaloneDeepDive";
import { hasStoryCard } from "./ogCard";

/* ---------------------------------------------------------------------------
   /story/[id] — the shareable, prerendered standalone Deep Dive.

   PRERENDERED at build time from the permanent printed archive (printed_stories,
   migration 075). generateStaticParams enumerates the WHOLE archive; the page,
   metadata, and sitemap all read the SINGLE module-level archive cache in
   lib/archive.ts, so building the entire archive is never an N+1 Supabase call.

   Static-export safe: async server component, no SSR/ISR/middleware/route
   handler. Every timestamp is preformatted at build (no Date.now/new Date in
   render) so the client's first paint is byte-identical (no React #418). NO
   client-side data fetch — the archive row carries everything.
   --------------------------------------------------------------------------- */

// Only build the ids we enumerate; any other /story/* path 404s (correct for a
// static export of a permanent archive). `force-static` keeps the segment fully
// static so an empty archive (generateStaticParams -> []) exports zero /story
// pages WITHOUT failing the build, instead of Next treating the dynamic segment
// as missing params under output: export.
export const dynamic = "force-static";
export const dynamicParams = false;

const MONTHS = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/** UTC dateline, deterministic: "Aug 8, 2026". */
function formatDatelineUTC(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}`;
}

/** Trim to a metadata-safe length on a word boundary. */
function clip(text: string, max: number): string {
  const t = (text || "").replace(/\s+/g, " ").trim();
  if (t.length <= max) return t;
  const cut = t.slice(0, max);
  const lastSpace = cut.lastIndexOf(" ");
  return `${(lastSpace > max * 0.6 ? cut.slice(0, lastSpace) : cut).trim()}...`;
}

/** ISO datetime for datePublished — prefer first_published, else midnight UTC
 *  of the printed date. This is the story's FIRST-seen moment. */
function publishedIso(row: { first_published: string | null; printed_on: string }): string {
  return row.first_published || `${row.printed_on}T00:00:00Z`;
}

/** ISO datetime for the DISPLAYED dateline — the most recent article in the
 *  cluster, not first-seen. `first_published` is the earliest member (a story
 *  running Aug 9-10 that first broke Aug 8 would otherwise mis-date as Aug 8).
 *  Best-available "most recent" signal: the latest member `published_at`, else
 *  the printed edition date, else the first-published fallback. */
function mostRecentIso(
  row: {
    first_published: string | null;
    printed_on: string;
    members: { published_at?: string | null }[] | null;
  },
): string {
  let latestMs = -Infinity;
  let latestIso = "";
  if (Array.isArray(row.members)) {
    for (const m of row.members) {
      if (!m.published_at) continue;
      const ms = new Date(m.published_at).getTime();
      if (!Number.isNaN(ms) && ms > latestMs) {
        latestMs = ms;
        latestIso = m.published_at;
      }
    }
  }
  if (latestIso) return latestIso;
  // No dated members: the edition date (printed_on) is the next-best recency
  // signal, always >= first_published.
  if (row.printed_on) return `${row.printed_on}T00:00:00Z`;
  return publishedIso(row);
}

// Sentinel id used ONLY when the archive is empty. Next 16 + output: export
// rejects a dynamic route whose generateStaticParams returns [] ("missing
// generateStaticParams"), which would fail the build on an empty archive — the
// task requires the opposite. So we emit exactly one placeholder param that the
// page renders as a 404 (notFound); it is never linked or listed in the
// sitemap, and it disappears the moment the archive has real rows.
const EMPTY_SENTINEL = "__no_archive__";

/* ── Prerender every archived story. Empty archive -> a single 404 sentinel so
      the build never fails on an empty archive (distinct from the front page's
      fail-loud on an empty feed). ──────────────────────────────────────────── */
export async function generateStaticParams(): Promise<{ id: string }[]> {
  const rows = await getArchiveRows();
  if (rows.length === 0) return [{ id: EMPTY_SENTINEL }];
  return rows.map((r) => ({ id: r.id }));
}

export async function generateMetadata(
  { params }: { params: Promise<{ id: string }> },
): Promise<Metadata> {
  const { id } = await params;
  const row = await getArchiveRowById(id);
  if (!row) {
    return { title: "Story | Void News" };
  }
  const title = `${row.title} | Void News`;
  const description = clip(
    // An excerpt is an outlet's sentence, not Void's: never this page's own
    // description (CEO 2026-12-17).
    (row.summary_tier !== "rule_based" && row.summary) ||
      `Cross-source bias analysis of "${row.title}" across ${row.source_count} outlets.`,
    160,
  );
  const url = `${SITE_URL}${storyHref(row.id)}`;
  // The latest edition's stories each have a card of their own
  // (opengraph-image.tsx). Next uses that file ONLY where the route does not
  // declare openGraph.images itself, so those stories must NOT set one here.
  // Every older permalink still shares the site brand card, and that one MUST
  // be declared explicitly: a route that sets its own openGraph does NOT
  // inherit openGraph.images from the root layout, so an omitted image would
  // leave twitter:card=summary_large_image pointing at nothing.
  const ownCard = await hasStoryCard(row.id);
  return {
    title,
    description,
    alternates: { canonical: url },
    openGraph: {
      title,
      description,
      url,
      type: "article",
      siteName: "Void News",
      ...(ownCard ? {} : { images: [OG_IMAGE] }),
    },
    twitter: {
      card: "summary_large_image",
      title,
      description,
      ...(ownCard ? {} : { images: [OG_IMAGE_URL] }),
    },
  };
}

/** Article headlines by URL from the live per-story file, read at build.
 *  Only a displayed story has one (public/data/deepdive/<cluster>.json); an
 *  older story's list shows outlet names, which is what the archive holds.
 *  Headlines only: the file's publisher summaries are never read here. */
function readHeadlines(clusterId: string | null | undefined): Map<string, string> | undefined {
  if (!clusterId || !/^[0-9a-f-]{36}$/.test(clusterId)) return undefined;
  const file = join(process.cwd(), "public", "data", "deepdive", `${clusterId}.json`);
  if (!existsSync(file)) return undefined;
  try {
    const rows = JSON.parse(readFileSync(file, "utf8")) as Array<{ article?: { url?: string; title?: string } }>;
    const map = new Map<string, string>();
    for (const r of rows) {
      const a = r?.article;
      if (a?.url && typeof a.title === "string" && a.title.trim()) map.set(a.url, a.title.trim());
    }
    return map;
  } catch {
    return undefined;
  }
}

export default async function StoryPage(
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  const row = await getArchiveRowById(id);
  if (!row) notFound();

  const story = archiveRowToStory(row);
  const spectrumSources = archiveMembersToSpectrumSources(row.members);
  const columnSources = archiveMembersToStorySources(row.members, readHeadlines(row.source_cluster_id));
  const hasBiasData = rowHasBiasData(row);
  /* The page carries at most print_archive.MEMBER_CAP members, so when it lists
     fewer outlets than the story's stored count the Bench is drawn from the
     stored per-outlet histogram, where the row has one (lib/archive.ts). */
  const listsFewer = columnSources.length < row.source_count;
  const storedHistogram = listsFewer ? storedOutletHistogram(row) : null;
  const roster = stateAffiliatedNames();
  const stateOutlets = [...new Set(spectrumSources.map((s) => s.name)
    .filter((n) => roster.has(n.trim().toLowerCase())))];

  /* Previous / next within THIS story's own edition, in its printed order
     (edition_position), which is the front page's order for that day. An
     older story's neighbours are its own day's, never today's. */
  const rows = await getArchiveRows();
  const edition = rows
    .filter((r) => r.printed_on === row.printed_on)
    .sort((a, b) => (a.edition_position ?? 0) - (b.edition_position ?? 0));
  const at = edition.findIndex((r) => r.id === row.id);
  const latest = rows.reduce((m, r) => (r.printed_on > m ? r.printed_on : m), "");
  const neighbour = (r?: typeof row) => (r ? { title: r.title, href: storyHref(r.id) } : null);
  const editionNav = at >= 0 ? {
    position: at + 1,
    total: edition.length,
    prev: neighbour(edition[at - 1]),
    next: neighbour(edition[at + 1]),
    editionLabel: row.printed_on === latest ? undefined : `the ${formatDatelineUTC(`${row.printed_on}T12:00:00Z`)} edition`,
  } : null;

  const iso = publishedIso(row);
  // The DISPLAYED dateline reflects the most recent article in the cluster, not
  // the first-seen date, so a story about today's events never reads as days old.
  const displayIso = mostRecentIso(row);
  const datelineLabel = formatDatelineUTC(displayIso);
  const url = `${SITE_URL}${storyHref(row.id)}`;

  // schema.org NewsArticle. datePublished from first_published (ISO). Publisher
  // + author are the Void News organization. No `image`: the share card is a
  // composed brand card, not a photograph OF the event, which is what a
  // schema.org `image` is read as.
  const jsonLd: Record<string, unknown> = {
    "@context": "https://schema.org",
    "@type": "NewsArticle",
    headline: row.title,
    description: clip(
      (row.summary_tier !== "rule_based" && row.summary) ||
        `Cross-source bias analysis of "${row.title}".`,
      200,
    ),
    datePublished: iso,
    dateModified: displayIso,
    url,
    mainEntityOfPage: { "@type": "WebPage", "@id": url },
    author: { "@type": "Organization", name: "Void News", url: SITE_URL },
    publisher: { "@type": "Organization", name: "Void News", url: SITE_URL },
    ...(row.category ? { articleSection: row.category } : {}),
  };

  return (
    <>
      <script
        type="application/ld+json"
        // Static JSON serialized at build time. `<` is escaped so a story title
        // containing markup can never prematurely close the </script>.
        dangerouslySetInnerHTML={{
          __html: JSON.stringify(jsonLd).replace(/</g, "\\u003c"),
        }}
      />
      <StandaloneDeepDive
        story={story}
        spectrumSources={spectrumSources}
        columnSources={columnSources}
        storedHistogram={storedHistogram}
        stateOutlets={stateOutlets}
        hasBiasData={hasBiasData}
        editionNav={editionNav}
        builtAt={displayIso}
        datelineLabel={datelineLabel}
        shareUrl={url}
        corrections={row.corrections ?? null}
      />
    </>
  );
}
