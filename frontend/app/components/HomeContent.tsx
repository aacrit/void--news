"use client";

import React, { Component, type ReactNode, useState, useEffect, useMemo, useCallback, useRef } from "react";
import dynamic from "next/dynamic";
import type { Edition, Category, Story } from "../lib/types";
import { EDITIONS } from "../lib/types";
import { mapClustersToStories, clusterHasRealSummary, FEED_ENRICHED_FIELDS, FEED_BASE_FIELDS } from "../lib/feedMapping";
import { supabase, supabaseError } from "../lib/supabase";
import { cacheGet, cacheSet } from "../lib/feedCache";
import { cleanFeedSummary } from "../lib/summaryHygiene";
import { BASE_PATH } from "../lib/utils";
import { pushDeepDive, replaceDeepDive, closeDeepDive, currentDeepDiveId, deepDiveTitle, restoreFeedTitle } from "../lib/deepDiveHistory";
import { useGridColumns } from "../lib/useGridColumns";
import LogoIcon from "./LogoIcon";
import { SEARCH_EVENT } from "./NavBar";
import LeadStory from "./LeadStory";
import StoryCard from "./StoryCard";
import LeanLabelLegend from "./LeanLabelLegend";
import FirstVisitNote from "./FirstVisitNote";
import { computeStoryFamilies } from "../lib/storyFamilies";
// Deep Dive is split by breakpoint (2026-08-09):
//   Desktop (>=768px): InlineDeepDive — an in-feed accordion that expands in
//     place (replaces the lead twin for a top story, splits the grid otherwise).
//   Mobile (<768px): DeepDive — a full-page "next screen" with its own Void News
//     masthead that replaces the feed entirely.
// Both lazy-loaded so their chunks stay off the initial homepage bundle.
const InlineDeepDive = dynamic(() => import("./InlineDeepDive"), { ssr: false });
const DeepDive = dynamic(() => import("./DeepDive"), { ssr: false });
import ErrorBoundary from "./ErrorBoundary";

/* DeepDive-specific ErrorBoundary — shows a dismissible error instead of
   crashing the entire feed when one bad cluster fails to render. */
class DeepDiveErrorBoundary extends Component<
  { children: ReactNode; onClose: () => void },
  { hasError: boolean }
> {
  constructor(props: { children: ReactNode; onClose: () => void }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError(): { hasError: boolean } {
    return { hasError: true };
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="deep-dive dd-error-boundary" role="dialog" aria-label="Error">
          <div className="dd-error-boundary__inner">
            <p className="text-base empty-state__body">
              Unable to load analysis for this story.
            </p>
            <button className="btn-primary" onClick={this.props.onClose}>Close</button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

import LoadingSkeleton from "./LoadingSkeleton";
import { useDailyBrief } from "./DailyBrief";
import SkyboxBanner from "./SkyboxBanner";
// FloatingPlayer is now mounted globally in MobileNav (layout.tsx) so it renders
// on every route, including /weekly. It reads the global AudioProvider directly.
import { hapticConfirm, hapticLight } from "../lib/haptics";
import { FEED_DISPLAYED, FEED_LEAD_BAND, FEED_MORE_STORIES } from "../lib/feedConfig";
import MoreStories from "./MoreStories";
const UnifiedOnboarding = dynamic(() => import("./UnifiedOnboarding"), { ssr: false });
import { useStoryKeyboardNav } from "./KeyboardShortcuts";
const KeyboardShortcutsOverlay = dynamic(() => import("./KeyboardShortcuts").then(m => ({ default: m.KeyboardShortcutsOverlay })), { ssr: false });
import InstallPrompt from "./InstallPrompt";
import MobileFeed from "./MobileFeed";
// WorldDivider removed 2026-06-02 — no overflow split in single-feed mode.
const SearchOverlay = dynamic(() => import("./SearchOverlay"), { ssr: false });

/* The cluster -> Story mapping and its bias_diversity helpers now live in
   ../lib/feedMapping (isomorphic, pure) so the build-time server fetch and the
   client retry path produce identical Story objects. */

/* ---------------------------------------------------------------------------
   Editorial feed constants — newspaper-principle (same feed for all readers)
   --------------------------------------------------------------------------- */

/** Hard cap: stories rendered in the main edition feed.
 *  2026-09-06: 50 -> 20 (CEO decision), read from frontend/config/feed.json so
 *  the pipeline's summary window, the build guard, the JSON-LD list and this
 *  slice can never drift apart again (they were four independent literals). */
const EDITION_FEED_SIZE = FEED_DISPLAYED;

/** Total fetched by the legacy client refetch path (dead since the Cloudflare
 *  migration: `supabase` is null without build env). Kept derived, not literal. */
const FETCH_LIMIT = FEED_DISPLAYED * 5;


interface HomeContentProps {
  initialEdition?: Edition;
  /** Build-time top-50 feed (prerendered front page). When present, the feed
   *  renders immediately from these and is NOT refetched on mount. */
  initialStories?: Story[];
  /** Edition build time (pipeline completed_at, ISO) captured at build. */
  initialBuiltAt?: string | null;
  /** Deterministic, build-time-formatted edition DATE (UTC). Rendered directly
   *  by NavBar so server and client first paint match exactly. The masthead
   *  TIME is NOT passed here: it is computed in the viewer's local zone after
   *  mount from initialBuiltAt (see NavBar), so no local string is ever baked. */
  editionDateline?: string;
  /** Outlets that reported in the latest edition, read at build from
   *  build-data/engine.json (lib/engineServer.ts). Null when the export does
   *  not carry it: the first-visit note then prints the roster alone. */
  reportingSources?: number | null;
}

/* ---------------------------------------------------------------------------
   HomeContent — News Feed
   Desktop: broadsheet grid — lead story + asymmetric layout + dense compact
   Mobile: single-column tabloid stack
   Edition is URL-driven: each edition has its own route.
   --------------------------------------------------------------------------- */

// 2026-06-02 single-feed — activeEdition collapsed to a constant.
// initialEdition prop kept for back-compat with /[edition]/page.tsx routes
// (which now redirect to /), but unused — the feed is always "world".
const activeEdition = "world" as const;

function HomeContentInner({
  initialEdition: _initialEdition = "world",
  initialStories,
  initialBuiltAt = null,
  editionDateline: _editionDateline,
  reportingSources = null,
}: HomeContentProps) {
  void _initialEdition;
  // The masthead (root layout) now carries the dateline; the prop stays so the
  // page's prerender contract is unchanged.
  void _editionDateline;

  // Prerendered front page: seed the feed from build-time data so the served
  // HTML (and the client's first paint) render the real top-50 immediately.
  const hasInitialData = useRef<boolean>(!!(initialStories && initialStories.length > 0));
  const [stories, setStories] = useState<Story[]>(initialStories ?? []);
  const [isLoading, setIsLoading] = useState(!hasInitialData.current);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(initialBuiltAt);
  // retryKey: incrementing triggers the data-fetch useEffect without a full
  // page reload — gives users a clean retry path from the error state.
  const [retryKey, setRetryKey] = useState(0);
  const [selectedStory, setSelectedStory] = useState<Story | null>(null);
  // False while the reader walks story to story inside an open Deep Dive, so
  // the inline block swaps in place instead of replaying the accordion.
  const [ddAnimate, setDdAnimate] = useState(true);
  // Neither Deep Dive mode uses a FLIP morph anymore: desktop expands inline
  // (InlineDeepDive accordion) and mobile pushes a full page, so the click-time
  // DOMRect is no longer captured.
  // Scroll position before the Deep Dive opened — restored on close.
  const scrollBeforeDeepDive = useRef<number>(0);
  // The control that opened the Deep Dive, so closing it gives focus back
  // there instead of dropping it on <body> (audit 2026-09-26, finding 5).
  const deepDiveOpener = useRef<string | null>(null);
  // Live mirror of the visible feed order — lets the (stable) Deep Dive prev/next
  // handler read the current list without a stale closure or churny deps.
  const visibleStoriesRef = useRef<Story[]>([]);
  // Fires once: open a story's deep dive from a ?story=<id> deep link
  // (used by void --revolt "related coverage" cross-links).
  const deepLinkHandled = useRef(false);

  // Initial value MUST be false (matches SSR) — the matchMedia useEffect below
  // promotes it to true on mobile after mount. Reading data-viewport synchronously
  // here caused React #418 hydration mismatch on every iPhone-width route because
  // the layout.tsx inline script set data-viewport='mobile' before hydration, but
  // SSR rendered with isMobile=false. 1-frame flash on mobile is unavoidable for
  // SSG; the useEffect runs in the first paint commit cycle.
  const [isMobile, setIsMobile] = useState(false);

  // Search overlay state
  const [searchOpen, setSearchOpen] = useState(false);
  // The root-mounted masthead's search button raises this event on the front
  // page; the overlay lives here with the feed it searches.
  useEffect(() => {
    const open = () => setSearchOpen(true);
    window.addEventListener(SEARCH_EVENT, open);
    return () => window.removeEventListener(SEARCH_EVENT, open);
  }, []);

  // Scroll-position preservation on Deep Dive open/close: the modal owns its own
  // body scroll-lock + restore; scrollBeforeDeepDive re-asserts it on close.

  // 2026-06-02 single-feed: edition transition / whip-pan plumbing removed
  // (rev 46 collapse-editions). Only one feed exists, so the switch never fires.

  // --- Pull-to-Refresh (mobile only) ---
  const [pullOffset, setPullOffset] = useState(0);
  const [isPulling, setIsPulling] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const pullStartRef = useRef<{ y: number; scrollY: number } | null>(null);
  const pullResetTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const PULL_THRESHOLD = 60; // px of visual displacement to trigger refresh

  const handlePullStart = useCallback((e: React.TouchEvent) => {
    if (!isMobile || isRefreshing || selectedStory) return;
    pullStartRef.current = {
      y: e.touches[0].clientY,
      scrollY: window.scrollY,
    };
  }, [isMobile, isRefreshing, selectedStory]);

  const handlePullMove = useCallback((e: React.TouchEvent) => {
    if (!pullStartRef.current || isRefreshing) return;
    // Only pull-to-refresh when at scroll top
    if (pullStartRef.current.scrollY > 5 && window.scrollY > 5) return;
    const deltaY = e.touches[0].clientY - pullStartRef.current.y;
    if (deltaY <= 0) { setPullOffset(0); return; }
    // Rubber-band resistance — progressive (native iOS feel)
    const offset = Math.min(Math.pow(deltaY, 0.7), 100);
    setPullOffset(offset);
    if (!isPulling && offset > 10) setIsPulling(true);
  }, [isRefreshing, isPulling]);

  const handlePullEnd = useCallback(() => {
    if (!isPulling) { pullStartRef.current = null; return; }
    if (pullOffset >= PULL_THRESHOLD) {
      // Trigger refresh
      hapticConfirm();
      setIsRefreshing(true);
      setPullOffset(40); // Hold at indicator position
      setRetryKey(k => k + 1);
      // Reset after data loads — clear any prior timer before scheduling a new one
      if (pullResetTimerRef.current !== null) clearTimeout(pullResetTimerRef.current);
      pullResetTimerRef.current = setTimeout(() => {
        pullResetTimerRef.current = null;
        setIsRefreshing(false);
        setPullOffset(0);
        setIsPulling(false);
      }, 1500);
    } else {
      // Cancel — spring back
      hapticLight();
      setPullOffset(0);
      setIsPulling(false);
    }
    pullStartRef.current = null;
  }, [isPulling, pullOffset]);

  // Cleanup timers on unmount to prevent state updates on unmounted component.
  useEffect(() => {
    return () => {
      if (pullResetTimerRef.current !== null) clearTimeout(pullResetTimerRef.current);
    };
  }, []);

  // Daily Brief state — shared between text + onair player
  // while DailyBriefText renders in the content area
  const dailyBriefState = useDailyBrief(activeEdition);

  // Open a story's Deep Dive. Records the scroll position and the opener, and
  // gives the open story its address (lib/deepDiveHistory): the permalink goes
  // on the history stack, so Back closes it, a reload lands on the story's
  // page and the title is the story's. The click-time rect is accepted for
  // call-site compatibility and unused.
  const handleStoryClick = useCallback((story: Story, _rect: DOMRect) => {
    void _rect;
    // Remember WHICH card, not the element: closing re-renders the grid (the
    // split halves become one section), so the element that was clicked is
    // gone by the time focus goes back. The card is found again by its id.
    const active = document.activeElement as HTMLElement | null;
    const card = active?.closest<HTMLElement>("[data-story-id]");
    deepDiveOpener.current = card?.getAttribute("data-story-id") ?? story.id;
    scrollBeforeDeepDive.current = window.scrollY;
    pushDeepDive(story);
    setDdAnimate(true);
    setSelectedStory(story);
  }, []);

  // The one place a Deep Dive actually closes. Reached from popstate (Back,
  // or a Close control that went back) and, when the entry is not ours, from
  // the control directly. Restores the feed's title, scroll and focus.
  const finishClose = useCallback(() => {
    const restore = scrollBeforeDeepDive.current;
    const openerId = deepDiveOpener.current;
    setSelectedStory(null);
    restoreFeedTitle();
    // CSS `scroll-behavior` reduced-motion overrides do not apply to
    // JS-initiated smooth scrolls; honor the preference explicitly.
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        window.scrollTo({ top: restore, behavior: smooth ? "smooth" : "auto" });
        if (openerId) {
          document
            .querySelector<HTMLElement>(`[data-story-id="${CSS.escape(openerId)}"] .story-card__stretch-link`)
            ?.focus({ preventScroll: true });
        }
      }),
    );
  }, []);

  // Close from a control (Close, Back to feed, Esc). Our entry goes back and
  // the popstate below finishes the close; anything else closes in place.
  const requestClose = useCallback(() => {
    if (!closeDeepDive()) finishClose();
  }, [finishClose]);

  // Close the mobile full-page Deep Dive, and collapse the desktop inline one.
  // Both route through history so Back and Close are the same act.
  const handleDeepDiveClose = requestClose;
  const handleInlineCollapse = requestClose;

  // Back / Forward. An entry carrying voidStory opens that story (Forward, or
  // a Back into an earlier open); any other entry means the reader left the
  // Deep Dive, so it closes.
  const selectedIdRef = useRef<string | null>(null);
  selectedIdRef.current = selectedStory?.id ?? null;
  useEffect(() => {
    const onPop = () => {
      const id = currentDeepDiveId();
      if (id) {
        const story = visibleStoriesRef.current.find((s) => s.id === id);
        if (story) {
          if (selectedIdRef.current === null) scrollBeforeDeepDive.current = window.scrollY;
          setDdAnimate(selectedIdRef.current === null);
          setSelectedStory(story);
          document.title = deepDiveTitle(story);
        }
        return;
      }
      if (selectedIdRef.current !== null) finishClose();
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [finishClose]);

  // Prev/Next inside the open Deep Dive: walks the visible feed order without
  // closing, and REPLACES the address so one Back still returns to the feed.
  const handleDeepDiveNav = useCallback((direction: "prev" | "next") => {
    const list = visibleStoriesRef.current;
    const current = selectedIdRef.current;
    if (!current) return;
    const idx = list.findIndex((s) => s.id === current);
    if (idx < 0) return;
    const next = list[direction === "prev" ? idx - 1 : idx + 1];
    if (!next) return;
    replaceDeepDive(next);
    setDdAnimate(false);
    setSelectedStory(next);
  }, []);

  // After the last story: back to the first, in place.
  const handleDeepDiveFirst = useCallback(() => {
    const first = visibleStoriesRef.current[0];
    if (!first) return;
    replaceDeepDive(first);
    setDdAnimate(false);
    setSelectedStory(first);
  }, []);

  // While a Deep Dive is open: J or ArrowRight walks to the next story, K or
  // ArrowLeft to the previous. The feed's own J/K stand down while it is open
  // (useStoryKeyboardNav's disabled flag), so the keys have one meaning each.
  useEffect(() => {
    if (!selectedStory) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      const k = e.key;
      if (k === "j" || k === "J" || k === "ArrowRight") { e.preventDefault(); handleDeepDiveNav("next"); }
      else if (k === "k" || k === "K" || k === "ArrowLeft") { e.preventDefault(); handleDeepDiveNav("prev"); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [selectedStory, handleDeepDiveNav]);

  // Leaving the page with a story open (a masthead link) must not strand the
  // story's title on the next route.
  useEffect(() => () => restoreFeedTitle(), []);

  // Detect mobile for feed layout — responsive to viewport changes.
  // F5: keep React state AND the documentElement `data-viewport` attribute in
  // sync with the live viewport on every resize. The layout.tsx inline script
  // stamps data-viewport ONCE before first paint but never updates it, while the
  // feed CSS keys `.mf` (MobileFeed) vs `.feed-grid` (desktop) visibility off it
  // ([data-viewport="mobile"] .feed-grid { display:none } and the mirror rule).
  // A live resize across 767px flips this React branch (MobileFeed <-> desktop
  // grid) but left data-viewport stale, so CSS hid the newly-rendered feed and
  // every card vanished until a fresh navigation re-ran the inline script. The
  // loaded `stories` state survives the resize (deps are [activeEdition,
  // retryKey], so no refetch/remount), so syncing the attribute is all that is
  // needed to keep the cards on screen through the breakpoint switch.
  useEffect(() => {
    const mql = window.matchMedia("(max-width: 767px)");
    const sync = (matches: boolean) => {
      setIsMobile(matches);
      document.documentElement.setAttribute("data-viewport", matches ? "mobile" : "desktop");
      // Canvas-cap freeze workaround (measured on news.voidvision.org, 2026-08).
      // .page-main carries `filter: var(--cin-grade)`, which makes it a composited
      // layer whose COMPUTED STYLE Chromium restores STALE on a back/forward
      // navigation across the 767px breakpoint (load mobile, resize to desktop
      // while off-page, navigate back). The media-query cascade is never re-run
      // for this element, so its max-width stays frozen at the mobile value
      // (--canvas-max flips to 100% under 767px) and the whole canvas spills
      // edge-to-edge at desktop width. Reflow, class toggles, even display:none
      // do NOT clear the freeze; only writing the max-width property directly
      // re-resolves it. So re-assert the cap inline here, mirroring the CSS
      // literal in layout.css (.page-main). The value string flips across the
      // breakpoint, which guarantees style invalidation. This runs on mount, on
      // every breakpoint change, and on pageshow (see onPageShow below), covering
      // every restore path. The unfiltered .site-footer recomputes on its own, so
      // its pure-CSS cap in layout.css needs no nudge. NOTE: the base CSS cap
      // still owns first paint (no FOUC, correct with JS disabled); this only
      // corrects the post-restore frozen value on the one composited element.
      const pm = document.querySelector<HTMLElement>(".page-main");
      if (pm) pm.style.maxWidth = matches ? "100%" : "min(92vw, 1600px)";
    };
    sync(mql.matches);
    const handler = (e: MediaQueryListEvent) => sync(e.matches);
    mql.addEventListener("change", handler);
    // F6 (bfcache restore): the layout.tsx inline bootstrap stamps data-viewport
    // ONCE at first paint and the `change` handler above keeps it live on
    // resize, but NEITHER runs when the browser restores this page from the
    // back/forward cache (pageshow with persisted=true re-shows the frozen DOM
    // + JS heap without re-executing the head script or re-running effects). If
    // the viewport crossed the 767px breakpoint while the page sat in bfcache,
    // both the `data-viewport` attribute AND the frozen React `isMobile` state
    // are stale on restore. The feed CSS keys the whole layout off the attribute
    // ([data-viewport="mobile"] hides .skybox/.hero-slot/.feed-grid/.edition-line;
    // [data-viewport="desktop"] hides .mf), so a stale value renders the wrong
    // layout on back-nav: the desktop broadsheet display:none'd on a phone, or
    // the mobile feed forced full-bleed on desktop (the width cap appears lost).
    // Re-sync from the LIVE viewport on every pageshow, which fixes both the
    // attribute and the React state. Idempotent on a normal load (persisted=false).
    const onPageShow = () => sync(window.matchMedia("(max-width: 767px)").matches);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      mql.removeEventListener("change", handler);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, []);

  /* ---- Stale-edition self-heal on resume (2026-08-11) ----
     Since rev 62 the top-50 feed is BAKED into the prerendered HTML and never
     refetched on the client, so an installed PWA / background tab resumed from
     memory shows yesterday's edition indefinitely (observed live: yesterday's
     summaries under a today-looking masthead). On visibility resume, if the
     baked edition is older than 20h a newer edition almost certainly exists;
     reload to pick up the fresh prerender. sessionStorage debounce (1h) makes
     a reload loop impossible if the server itself is still serving the old
     build. Normal same-day resumes never trigger this. */
  useEffect(() => {
    if (!initialBuiltAt) return;
    const builtMs = Date.parse(initialBuiltAt);
    if (Number.isNaN(builtMs)) return;
    const EDITION_STALE_MS = 20 * 60 * 60 * 1000;
    const RELOAD_DEBOUNCE_MS = 60 * 60 * 1000;
    const KEY = "void-news-stale-reload-at";
    const onResume = () => {
      if (document.visibilityState !== "visible") return;
      if (Date.now() - builtMs < EDITION_STALE_MS) return;
      try {
        const last = Number(sessionStorage.getItem(KEY) ?? 0);
        if (Date.now() - last < RELOAD_DEBOUNCE_MS) return;
        sessionStorage.setItem(KEY, String(Date.now()));
      } catch {
        /* storage unavailable — still reload once per resume */
      }
      window.location.reload();
    };
    document.addEventListener("visibilitychange", onResume);
    return () => document.removeEventListener("visibilitychange", onResume);
  }, [initialBuiltAt]);

  // Cmd+K / Ctrl+K toggles search; a bare "/" opens it, the way every
  // reader of a search box expects, unless the reader is already typing.
  useEffect(() => {
    function handleCmdK(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setSearchOpen((v) => !v);
        return;
      }
      if (e.key === "/" && !e.metaKey && !e.ctrlKey && !e.altKey) {
        const t = e.target as HTMLElement | null;
        if (t && (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t.isContentEditable)) return;
        e.preventDefault();
        setSearchOpen(true);
      }
    }
    document.addEventListener("keydown", handleCmdK);
    return () => document.removeEventListener("keydown", handleCmdK);
  }, []);

  // 2026-06-02 single-feed — edition switch effects removed (was whip pan,
  // cross-fade, localStorage, URL push, data-edition attribute). The page
  // is always "world" and the URL never changes from /.
  useEffect(() => {
    document.documentElement.setAttribute("data-edition", "world");
  }, []);

  // Scene 7: Practical light warmth propagation — when audio is playing,
  // the page-main receives a subtle warm sepia tint (motivated by the
  // OnAir "practical" light source). The CSS rule .page-main--audio-playing
  // applies sepia(0.01) layered on top of the existing color grade.
  useEffect(() => {
    const el = document.querySelector('.page-main');
    if (!el) return;
    if (dailyBriefState.isPlaying) {
      el.classList.add('page-main--audio-playing');
    } else {
      el.classList.remove('page-main--audio-playing');
    }
  }, [dailyBriefState.isPlaying]);

  // Coerce cached Story fields to strings — localStorage may contain stale
  // data from before JSONB coercion was added, triggering React #310.
  function sanitizeStory(s: Story): Story {
    return {
      ...s,
      title: typeof s.title === "string" ? s.title : String(s.title ?? ""),
      // Belt-and-suspenders: drop any cached raw-excerpt summary so the card
      // shows its neutral pending line instead of scraped garbage.
      summary: cleanFeedSummary(
        typeof s.summary === "string" ? s.summary : String(s.summary ?? ""),
        typeof s.title === "string" ? s.title : "",
      ),
      category: (typeof s.category === "string" ? s.category : "Politics") as Category,
      deepDive: s.deepDive ? {
        ...s.deepDive,
        consensus: Array.isArray(s.deepDive.consensus)
          ? s.deepDive.consensus.map((p: unknown) => typeof p === "string" ? p : String(p ?? ""))
          : [],
        divergence: Array.isArray(s.deepDive.divergence)
          ? s.deepDive.divergence.map((p: unknown) => typeof p === "string" ? p : String(p ?? ""))
          : [],
      } : undefined,
    };
  }

  useEffect(() => {
    // Prerendered path (front page): the top-50 feed is baked into the HTML at
    // build time and seeded into state above. Do NOT refetch on mount — the
    // feed changes once a day, and a mount refetch is exactly what reintroduced
    // the React #418 hydration mismatch this file shipped before. retryKey>0
    // (Retry button / pull-to-refresh) still fetches fresh data on demand.
    if (retryKey === 0 && hasInitialData.current) {
      return;
    }

    const controller = new AbortController();

    // Stale-while-revalidate via IndexedDB: show cached stories instantly
    // on repeat visits (no loading skeleton), then fetch fresh data in
    // background and silently swap when ready.
    let hasCachedData = false;

    async function loadCachedStories() {
      const cacheKey = `feed-${activeEdition}`;
      const cached = await cacheGet<Story[]>(cacheKey);
      if (cached && cached.data.length > 0 && !controller.signal.aborted) {
        setStories(cached.data.map(sanitizeStory));
        setIsLoading(false);
        hasCachedData = true;
      }
    }

    async function loadFromSupabase() {
      // Only show loading skeleton when there is no cached data to display.
      // On repeat visits, cached stories are already rendered — skeleton would
      // flash over visible content.
      if (!hasCachedData) {
        setIsLoading(true);
      }
      setError(null);

      // Guard: if Supabase client is unavailable, surface a user-friendly error
      // rather than throwing a TypeError on the first .from() call.
      if (!supabase) {
        setError(supabaseError ?? "Unable to connect to data source.");
        setIsLoading(false);
        return;
      }

      try {
        // is_international is added by the 2026-05-15 pipeline upgrade. Older
        // schemas don't have the column — the enriched-fields select will fail
        // and we fall back to base, which silently treats every story as
        // non-international (no World overflow rendered).
        // 2026-05-24 v2 — added is_headline + headline_confidence (migration 059).
        // Used to render the HEADLINE badge and to prioritize sort on /world.
        const enrichedFields = FEED_ENRICHED_FIELDS;
        const baseFields = FEED_BASE_FIELDS;

        // Single daily feed — rank_world is the sole rank column (the other
        // per-edition rank columns were dropped by migration 061).
        const rankColumn = "rank_world" as const;

        /* eslint-disable @typescript-eslint/no-explicit-any */
        // One feed query with tiered field fallback: enriched -> enriched-minus-
        // is_international (older schema) -> base. Returns the PostgREST result
        // plus which field set won so downstream mapping knows what's present.
        const runFeedQuery = async (): Promise<{ res: any; enriched: boolean }> => {
          let enriched = true;
          let r: any = await supabase!
            .from("story_clusters")
            .select(enrichedFields)
            .contains("sections", [activeEdition])
            .order(rankColumn, { ascending: false })
            .limit(FETCH_LIMIT);
          if (r.error) {
            r = await supabase!
              .from("story_clusters")
              .select(enrichedFields.replace(",is_international", ""))
              .contains("sections", [activeEdition])
              .order(rankColumn, { ascending: false })
              .limit(FETCH_LIMIT);
          }
          if (r.error) {
            enriched = false;
            r = await supabase!
              .from("story_clusters")
              .select(baseFields)
              .contains("sections", [activeEdition])
              .order("first_published", { ascending: false })
              .limit(FETCH_LIMIT);
          }
          return { res: r, enriched };
        };

        // F1: the sole homepage feed query intermittently 500s (PostgREST) and,
        // when it does, previously blanked the page with no signal. Retry with
        // exponential backoff (400ms, 900ms) on error OR empty before giving up,
        // so a transient failure or a mid-write empty read self-heals. A genuine
        // empty (pipeline mid-run) simply exhausts the retries and falls through
        // to the "warming up" state below; a persistent error surfaces the
        // distinct failed state (visible editorial line + Retry button).
        const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
        const BACKOFF_MS = [400, 900];
        let res: any = null;
        let usingEnriched = true;
        for (let attempt = 0; attempt < 3; attempt++) {
          const out = await runFeedQuery();
          if (controller.signal.aborted) return;
          res = out.res;
          usingEnriched = out.enriched;
          const rowCount = res.error ? 0 : (res.data?.length ?? 0);
          if (!res.error && rowCount > 0) break;
          if (attempt < BACKOFF_MS.length) {
            await sleep(BACKOFF_MS[attempt]);
            if (controller.signal.aborted) return;
          }
        }
        /* eslint-enable @typescript-eslint/no-explicit-any */

        // Persistent failure after all retries — surface a visible, on-brand
        // failed state rather than a blank feed. If cached stories are already
        // on screen (repeat visitor), keep them and fail silently in the
        // background instead of replacing content with an error.
        if (!res || res.error) {
          if (!hasCachedData) {
            setError("Today's edition is taking a moment to load.");
          }
          setIsLoading(false);
          return;
        }

        const clusters = res.data || [];

        if (clusters.length === 0) {
          // When Supabase returns empty (pipeline mid-run, transient DB gap),
          // keep showing any cached data already on screen rather than blanking.
          if (!hasCachedData) {
            // Last resort: try IndexedDB for any previously cached feed
            const cached = await cacheGet<Story[]>(`feed-${activeEdition}`);
            if (cached && cached.data.length > 0) {
              setStories(cached.data.map(sanitizeStory));
              setIsLoading(false);
              return;
            }
            setStories([]);
          }
          setIsLoading(false);
          return;
        }

        if (controller.signal.aborted) return;

        // P0 (2026-08-11): drop unsummarized clusters (raw scraped text) before
        // mapping, identical to the build-time server fetch, so the client retry
        // / "show more" path can never render an unsummarized card either.
        const summarizedClusters = clusters.filter((c: Record<string, unknown>) =>
          clusterHasRealSummary(c, usingEnriched),
        );
        // Shared, isomorphic mapping (identical to the build-time server fetch).
        const mappedStories: Story[] = mapClustersToStories(summarizedClusters, usingEnriched);

        setStories(mappedStories);
        setIsLoading(false);

        // Persist to IndexedDB for instant render on next visit. Cache the
        // full fetched set so the World overflow renders instantly too.
        cacheSet(`feed-${activeEdition}`, mappedStories.slice(0, FETCH_LIMIT), activeEdition);

        const { data: run } = await supabase
          .from("pipeline_runs")
          .select("completed_at")
          .eq("status", "completed")
          .order("completed_at", { ascending: false })
          .limit(1)
          .single();

        if (!controller.signal.aborted && run?.completed_at) {
          setLastUpdated(run.completed_at);
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load stories");
          setIsLoading(false);
        }
      }
    }

    // Load cached data first (instant), then revalidate from Supabase.
    // Sequential: cache read must complete before Supabase fetch starts
    // so we know whether to show the loading skeleton.
    loadCachedStories().then(() => loadFromSupabase());
    return () => controller.abort();
  }, [activeEdition, retryKey]);

  // Defensive strip of legacy ?lean=&cat= params from old shareable links.
  // Filters were removed in 2026-05-15 redesign — these params no longer
  // do anything, so clean them out of the URL on mount.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const url = new URL(window.location.href);
    let changed = false;
    for (const key of ["lean", "cat"]) {
      if (url.searchParams.has(key)) {
        url.searchParams.delete(key);
        changed = true;
      }
    }
    if (changed) window.history.replaceState({}, "", url.toString());
  }, []);

  const filteredStories = useMemo(() => {
    // Quality floor: hide clusters with fewer than 3 sources.
    // Single-source wire regurgitations and 2-source duds are low-signal.
    // Three sources = minimum 2 independent editorial decisions to cover a story.
    // Server-side ranker enforces topic diversity and rank order — no
    // client-side filtering or category cap. Pure curation.
    return stories.filter((s) => (s.sigilData?.sourceCount ?? s.source?.count ?? 0) >= 3);
  }, [stories]);

  // Main feed = the top EDITION_FEED_SIZE by rank, all rendered at once.
  // Server-side ranker is the editorial source of truth; no client reordering.
  const mainPool = useMemo(
    () => filteredStories.slice(0, EDITION_FEED_SIZE),
    [filteredStories],
  );

  // The "More stories" band: the next ranks after the cards, as headline links
  // to their printed pages (MoreStories filters to stories that have one).
  const moreStories = useMemo(
    () => filteredStories.slice(EDITION_FEED_SIZE, EDITION_FEED_SIZE + FEED_MORE_STORIES),
    [filteredStories],
  );

  // Deep link: ?story=<id> opens that story's inline deep dive once the feed
  // has loaded. Used by void --revolt to jump into a story's popout. No-ops
  // silently if the story isn't in the loaded feed.
  useEffect(() => {
    if (deepLinkHandled.current || typeof window === "undefined") return;
    if (filteredStories.length === 0) return;
    const id = new URL(window.location.href).searchParams.get("story");
    if (!id) { deepLinkHandled.current = true; return; }
    const story = filteredStories.find((s) => s.id === id);
    deepLinkHandled.current = true;
    // The feed's own address goes back first, so the Deep Dive's entry is
    // pushed on top of "/" and Back returns to the feed.
    const url = new URL(window.location.href);
    url.searchParams.delete("story");
    window.history.replaceState(window.history.state, "", url.toString());
    if (!story) return;
    handleStoryClick(story, new DOMRect());
    requestAnimationFrame(() => {
      document.querySelector(`[data-story-id="${id}"]`)?.scrollIntoView({ block: "start" });
    });
  }, [filteredStories, handleStoryClick]);

  // All curated stories render at once (see FEED_DISPLAYED). Lightweight text cards, so
  // there is no progressive-disclosure gate. Editor sorts; the full feed shows.
  const mainStories = mainPool;

  /* Same-Story Cluster Family detection. When two or more top-10 cards
     are angles on the same event (Beijing summit, Iran ceasefire collapse),
     compute the family relationship from stemmed-title Jaccard and pass
     it down so StoryCard can render a "Related: N angles" chip. Catches
     the rare cases where the hardened clustering engine (rev 44) keeps
     legitimately-related sub-stories apart. */
  const storyFamilies = useMemo(
    () => computeStoryFamilies(mainStories, { topN: FEED_LEAD_BAND, jaccardFloor: 0.30 }),
    [mainStories],
  );

  // 2026-06-02 single-feed — the /world overflow split is gone; the homepage
  // shows a single flow of EDITION_FEED_SIZE stories. The legacy world-overflow
  // scaffolding (WORLD_OVERFLOW_SIZE / worldOverflow / mainIds) went 2026-08-08.

  // v3 (2026-05-14): twin top stories, ranks 0 and 1 share the hero canvas
  // as co-equal "Top Story" leads. The grid below holds every remaining rank.
  const twinLeads = mainStories.slice(0, 2);
  const gridStories = mainStories.slice(2);

  // --- Desktop inline Deep Dive split -------------------------------------
  // When a story is open on desktop the feed splits around it so the expanded
  // InlineDeepDive renders full-width in the document flow. On mobile the Deep
  // Dive is a separate full-page screen (see the early return below), so the
  // split only applies to the desktop broadsheet.
  const inlineActive = !isMobile && selectedStory != null;
  // Index of the open story within mainStories: 0/1 = twin lead, >=2 = grid.
  const inlineIndex = inlineActive
    ? mainStories.findIndex((s) => s.id === selectedStory!.id)
    : -1;
  // Open story is one of the two twin leads: the Deep Dive goes under the
  // lead block, and both leads stay (the first is the page's h1).
  const inlineInLead = inlineActive && inlineIndex >= 0 && inlineIndex < 2;
  // Open story is in the grid: the Deep Dive goes after the END of its
  // visual row, so the opened card and its row-mates stay where they were.
  // It used to split at the card itself, removing it and pushing the rest of
  // its row below the Deep Dive (audit 2026-09-26, finding 4). The column
  // count is the grid's own (responsive.css bands), read from the viewport.
  const gridCols = useGridColumns();
  const inlineGridSplit = inlineActive && inlineIndex >= 2
    ? Math.min(gridStories.length - 1, Math.floor((inlineIndex - 2) / gridCols) * gridCols + gridCols - 1)
    : -1;
  const openGridIndex = inlineActive && inlineIndex >= 2 ? inlineIndex - 2 : -1;

  // Lead hero image removed 2026-05-13 — text-only newspaper composition.

  // Continuous-scroll set: the single 50-story feed. Keyboard nav (J/K) and
  // Deep Dive prev/next traverse this order; Search also operates on this set.
  const visibleStories = useMemo(
    () => [...mainStories],
    [mainStories],
  );
  // Keep the ref current so handleDeepDiveNav (stable identity) always walks the
  // latest order. Assigning a ref during render is idempotent and safe.
  visibleStoriesRef.current = visibleStories;

  // Stable key per edition — when activeEdition changes the grid replays its
  // entrance animation. Filters are gone, so the key only varies by edition.
  const filterKey = activeEdition;

  // Keyboard navigation — J/K to move through stories, Enter to open Deep Dive
  const kbdSelectStory = useCallback((index: number) => {
    if (index >= 0 && index < visibleStories.length) {
      handleStoryClick(visibleStories[index], new DOMRect());
    }
  }, [visibleStories, handleStoryClick]);

  const kbdFocusIndex = useStoryKeyboardNav(
    visibleStories,
    kbdSelectStory,
    !!selectedStory,
  );

  // Single grid-card renderer — shared by the unsplit grid and both halves of
  // the inline split so the index-derived props (globalIndex, variant, family,
  // keyboard focus) stay identical regardless of which path renders the card.
  // `idx` is the card's position within gridStories (rank = idx + 2). Declared
  // after kbdFocusIndex since it closes over it.
  const renderGridCard = useCallback(
    (story: Story, idx: number) => {
      const gi = 2 + idx;
      const variant: "digest" | "wire" = idx < 8 ? "digest" : "wire";
      const family = storyFamilies.get(story.id);
      return (
        <div key={story.id} className="feed-grid__item" data-open={idx === openGridIndex ? "true" : undefined}>
          <StoryCard
            story={story}
            index={idx + 2}
            onStoryClick={handleStoryClick}
            globalIndex={gi}
            kbdFocused={kbdFocusIndex === gi}
            variant={variant}
            family={family}
          />
        </div>
      );
    },
    [storyFamilies, handleStoryClick, kbdFocusIndex, openGridIndex],
  );

  // Search: when a result is selected, open its Deep Dive
  const handleSearchSelect = useCallback((story: Story) => {
    setSearchOpen(false);
    handleStoryClick(story, new DOMRect());
  }, [handleStoryClick]);

  const editionMeta = EDITIONS.find((e) => e.slug === activeEdition) ?? EDITIONS[0];

  // Mobile: the Deep Dive is a full-page "next screen" that REPLACES the feed.
  // Rendered here (before the feed markup) so it fills the viewport with its own
  // Void News masthead; the feed underneath is gone, not dimmed. history.pushState
  // (inside DeepDive) makes the hardware Back button return to this feed. All
  // hooks above have already run, so this conditional return is hook-safe.
  if (isMobile && selectedStory) {
    return (
      <DeepDiveErrorBoundary onClose={handleDeepDiveClose}>
        <DeepDive
          story={selectedStory}
          onClose={handleDeepDiveClose}
          onNavigate={handleDeepDiveNav}
          onFirst={handleDeepDiveFirst}
          storyIndex={visibleStories.findIndex((s) => s.id === selectedStory.id)}
          totalStories={visibleStories.length}
          prevStory={visibleStories[visibleStories.findIndex((s) => s.id === selectedStory.id) - 1] ?? null}
          nextStory={visibleStories[visibleStories.findIndex((s) => s.id === selectedStory.id) + 1] ?? null}
          editionBuiltAt={lastUpdated}
        />
      </DeepDiveErrorBoundary>
    );
  }

  return (
    <div className="page-container">
      {/* The masthead is mounted once in the root layout; it raises
          SEARCH_EVENT on the front page and this component listens. */}
      <main
        id="main-content"
        className="page-main"
        onTouchStart={handlePullStart}
        onTouchMove={handlePullMove}
        onTouchEnd={handlePullEnd}
      >
        {/* Masthead tagline moved into the NavBar (2026-08-02). The former
            full-width ".home-flag" strip was removed so the feed starts higher
            on both mobile and desktop; "See through the void." now renders as
            an inline italic subline beside the wordmark in the top bar. */}

        {/* Pull-to-refresh indicator (mobile) */}
        {(isPulling || isRefreshing) && (
          <div
            className="pull-to-refresh"
            style={{
              height: `${pullOffset}px`,
              opacity: Math.min(1, pullOffset / PULL_THRESHOLD),
              transition: isPulling ? "none" : "height 300ms var(--spring-snappy), opacity 300ms ease-out",
            }}
          >
            <div className="pull-to-refresh__spinner">
              <LogoIcon size={24} animation={isRefreshing ? "analyzing" : "idle"} />
            </div>
          </div>
        )}

        {/* Filters now integrated into NavBar — no separate filter row */}

        {/* First visit: one sentence under the dateline saying what Void is
            and how to read a card, with the legend and /about (P1-14). */}
        <FirstVisitNote reportingSources={reportingSources} />

        {/* Live region, loading, error, empty states, story grids */}
        <>
            {/* Live region for screen readers — announces the story count. */}
            <div aria-live="polite" className="sr-only">
              {!isLoading && mainStories.length > 0 &&
                `${mainStories.length} stories loaded. Press ? for keyboard shortcuts.`}
            </div>

            {/* Loading skeleton */}
            {isLoading && <LoadingSkeleton />}

            {/* Failed state (F1) — distinct from "genuinely empty" below. Shows
                only after the feed query exhausts its retries with a persistent
                error and no cached edition is on screen. On-brand editorial line
                plus a Retry that re-runs the fetch via retryKey. No blank page. */}
            {error && !isLoading && (
              <div className="empty-state" role="alert">
                <LogoIcon size={56} animation="idle" />
                <h2 className="text-xl" style={{ color: "var(--fg-primary)", marginBottom: "var(--space-3)" }}>
                  {error}
                </h2>
                <p className="text-base" style={{ color: "var(--fg-tertiary)", lineHeight: 1.6, marginBottom: "var(--space-4)" }}>
                  The wire hiccuped on its way to the page. One more try usually sets it right.
                </p>
                <button
                  className="btn-primary"
                  onClick={() => setRetryKey((k) => k + 1)}
                >
                  Retry
                </button>
              </div>
            )}

            {/* Empty state — no data from pipeline yet */}
            {!isLoading && !error && stories.length === 0 && (
              <div className="empty-state">
                <LogoIcon size={56} animation="analyzing" />
                <h2 className="text-xl" style={{ color: "var(--fg-primary)", marginBottom: "var(--space-3)" }}>
                  The Presses Are Warming Up
                </h2>
                <p className="text-base" style={{ color: "var(--fg-tertiary)", lineHeight: 1.6, marginBottom: "var(--space-4)" }}>
                  No stories yet. The pipeline is still collecting and analyzing
                  sources. The next update will appear shortly.
                </p>
                <p className="edition-meta">
                  One edition a day. The next one is on its way.
                </p>
              </div>
            )}

            {/* News feed — mobile gets MobileFeed, desktop keeps broadsheet */}
            {!isLoading && stories.length > 0 && (
              isMobile ? (
                <>
                  <MobileFeed
                    stories={mainStories}
                    dailyBriefState={dailyBriefState}
                    onStoryClick={handleStoryClick}
                    filterKey={filterKey}
                    kbdFocusIndex={kbdFocusIndex}
                    editionMeta={editionMeta}
                  />
                  <MoreStories stories={moreStories} startRank={EDITION_FEED_SIZE + 1} />

                  {/* World overflow — international stories that didn't make
                      the homepage cut. Rendered inline as one continuous scroll
                      below the main feed; kbdFocusIndex offset by mainStories.length. */}
                  {/* World overflow removed 2026-06-02 single-feed. */}
                </>
              ) : (
                <>
                  <div className="skybox">
                    <SkyboxBanner state={dailyBriefState} />
                  </div>

                  {/* Boundary line — marks where "about the day" (the brief) ends
                      and "the day" (the story feed) begins. The decorative label
                      is aria-hidden; the legend button beside it stays reachable. */}
                  <div className="feed-start">
                    <span aria-hidden="true">Today&rsquo;s Top Stories</span>
                    <LeanLabelLegend />
                  </div>

                  {/* Twin top stories — ranks 0 and 1, co-equal "Top Story"
                      leads side-by-side in a 50/50 split (vertical stack on
                      <1024px). Both wear the badge. v3 2026-05-14.
                      Inline mode: when one of the twin leads is open, the whole
                      twin block is replaced by the full-width InlineDeepDive. */}
                  {twinLeads.length > 0 && (
                    <div key={filterKey} className={`lead-twin hero-slot${inlineActive ? " lead-twin--recede" : ""}`}>
                      {twinLeads.map((story, idx) => (
                        <LeadStory
                          key={story.id}
                          story={story}
                          rank={idx}
                          twin={twinLeads.length === 2}
                          onStoryClick={handleStoryClick}
                          kbdFocused={kbdFocusIndex === idx}
                          open={inlineInLead && inlineIndex === idx}
                        />
                      ))}
                    </div>
                  )}
                  {inlineInLead && (
                    <InlineDeepDive key={selectedStory!.id} story={selectedStory!} onCollapse={handleInlineCollapse} onNavigate={handleDeepDiveNav} onFirst={handleDeepDiveFirst} animate={ddAnimate} storyIndex={inlineIndex} totalStories={visibleStories.length} nextStory={visibleStories[inlineIndex + 1] ?? null} prevStory={visibleStories[inlineIndex - 1] ?? null} />
                  )}

                  {/* Grid below twin leads. The first 8 grid cards render as
                      digest, the rest as wire. At the 20-story feed that is
                      2 twin leads + 8 digest + 10 wire = 20 cards.
                      Inline mode: when a grid card is open, the grid is split
                      into two sub-grids with the full-width InlineDeepDive
                      between them (one <section> each avoids the empty-cell gap
                      that grid-column:1/-1 would leave). The original grid index
                      is preserved on each card so variant + globalIndex math is
                      identical to the unsplit grid. */}
                  {gridStories.length > 0 && (
                    inlineGridSplit >= 0 ? (
                      <React.Fragment key={`grid-split-${filterKey}`}>
                        <section aria-label="Stories" className="feed-grid feed-grid--recede">
                          {gridStories.slice(0, inlineGridSplit + 1).map((story, idx) =>
                            renderGridCard(story, idx),
                          )}
                        </section>
                        <InlineDeepDive key={selectedStory!.id} story={selectedStory!} onCollapse={handleInlineCollapse} onNavigate={handleDeepDiveNav} onFirst={handleDeepDiveFirst} animate={ddAnimate} storyIndex={inlineIndex} totalStories={visibleStories.length} nextStory={visibleStories[inlineIndex + 1] ?? null} prevStory={visibleStories[inlineIndex - 1] ?? null} />
                        {inlineGridSplit < gridStories.length - 1 && (
                          <section aria-label="Stories" className="feed-grid feed-grid--recede">
                            {gridStories.slice(inlineGridSplit + 1).map((story, sIdx) =>
                              renderGridCard(story, inlineGridSplit + 1 + sIdx),
                            )}
                          </section>
                        )}
                      </React.Fragment>
                    ) : (
                      <section key={`grid-${filterKey}`} aria-label="Stories" className="feed-grid">
                        {gridStories.map((story, idx) => renderGridCard(story, idx))}
                      </section>
                    )
                  )}

                  {/* World overflow removed 2026-06-02 single-feed. */}

                  <MoreStories stories={moreStories} startRank={EDITION_FEED_SIZE + 1} />

                  {/* The wordmark used to render in this line as well as in
                      the footer immediately below it, with nothing between the
                      two, so the page ended "20 stories VOID NEWS VOID NEWS".
                      Reported seven times. The footer owns the wordmark; this
                      line owns the count. */}
                  {visibleStories.length > 0 && (
                    <div className="edition-line">
                      <span className="edition-meta">
                        {mainStories.length} stories
                      </span>
                    </div>
                  )}
                </>
              )
            )}
        </>
      </main>


      {/* Deep Dive is split by breakpoint (2026-08-09): desktop renders the
           InlineDeepDive inline in the feed above (twin replacement or grid
           split); mobile renders the full-page DeepDive via the early return at
           the top of this component. Neither is a modal, so nothing is rendered
           here at the page tail. */}

      {/* Search overlay — Cmd+K. Search across main feed + World overflow. */}
      <SearchOverlay
        stories={visibleStories}
        onStorySelect={handleSearchSelect}
        isOpen={searchOpen}
        onClose={() => setSearchOpen(false)}
      />

      {/* The tour, offered ONCE on arrival (P1-14, 2026-10-02). It was
          disabled 2026-08-04 because it launched itself; it now only offers,
          in a dismissible card, and never offers again whatever the answer. */}
      <UnifiedOnboarding active={!isLoading && stories.length > 0} />

      {/* Keyboard shortcuts overlay — press ? to toggle */}
      <KeyboardShortcutsOverlay />

      {/* PWA install prompt — 2nd+ visit, above bottom nav */}
      <InstallPrompt />

      {/* FloatingPlayer moved to MobileNav (layout-level) so it is global across
          routes. dailyBriefState is still consumed above (SkyboxBanner etc.). */}
    </div>
  );
}

export default function HomeContent({
  initialEdition = "world",
  initialStories,
  initialBuiltAt = null,
  editionDateline,
  reportingSources = null,
}: HomeContentProps) {
  return (
    <ErrorBoundary>
      <HomeContentInner
        initialEdition={initialEdition}
        initialStories={initialStories}
        initialBuiltAt={initialBuiltAt}
        editionDateline={editionDateline}
        reportingSources={reportingSources}
      />
    </ErrorBoundary>
  );
}
