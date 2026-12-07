import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import "./globals.css";
import AudioProvider from "./components/AudioProvider";
import MobileNav from "./components/MobileNav";
import NavBar from "./components/NavBar";
import Footer from "./components/Footer";
import ExperimentalBanner from "./components/ExperimentalBanner";
import { BASE_PATH } from "./lib/utils";
import { getInitialBrief } from "./lib/serverBrief";
import { fetchInitialFeed } from "./lib/serverFeed";
import { ROSTER_SOURCES_TEXT } from "./lib/rosterConfig";

/* ---------------------------------------------------------------------------
   Four Voices of Type
   Editorial:  Playfair Display — headlines, story titles, section headers
   Structural: Inter — body text, navigation, labels, buttons
   Meta:       Barlow Condensed — editorial metadata (source counts, categories,
               timestamps, velocity) — condensed grotesque in the Franklin Gothic
               / News Gothic newspaper tradition
   Data:       IBM Plex Mono — bias scores, numeric data, tabular figures —
               humanist mono with institutional warmth (not a coding font)
   --------------------------------------------------------------------------- */

// Self-hosted (app/fonts/, latin subset, all SIL OFL). next/font/google fetched
// the CSS at build time, so the build depended on whatever Google served the
// runner: on 2026-10-02 it handed CI `fonts.gstatic.com/l/font?kit=..&skey=..`
// URLs, which Next 16.3's font loader rejects ("next/font/google queries have
// exactly one entry"), and the build failed three times in a row while the same
// commit built locally. Inter and Playfair Display are variable files covering
// every weight used here.
const playfair = localFont({
  src: [{ path: "./fonts/playfair-display-latin-var.woff2", weight: "400 700", style: "normal" }],
  variable: "--font-playfair",
  display: "swap",
  adjustFontFallback: "Times New Roman",
});

const inter = localFont({
  src: [{ path: "./fonts/inter-latin-var.woff2", weight: "400 600", style: "normal" }],
  variable: "--font-inter",
  display: "swap",
});

// Barlow Condensed (meta labels) is not on the critical render
// path, so don't preload it — keeps Playfair + Inter uncontended at FCP.
const barlowCondensed = localFont({
  src: [
    { path: "./fonts/barlow-condensed-400-latin.woff2", weight: "400", style: "normal" },
    { path: "./fonts/barlow-condensed-500-latin.woff2", weight: "500", style: "normal" },
    { path: "./fonts/barlow-condensed-600-latin.woff2", weight: "600", style: "normal" },
  ],
  variable: "--font-barlow",
  display: "swap",
  preload: false,
});

// IBM Plex Mono IS on the critical path from 768px up: the masthead's
// dateline and the experimental badge are set in it, and its late swap
// resized the masthead row and moved the right-hand nav: the
// likeliest source of the layout shift of 0.02 to 0.047 at 768 and wider on
// every route (audit 2 F8; reproduced locally with fonts delayed). One weight, latin
// only, so the preload is one small file.
const ibmPlexMono = localFont({
  src: [{ path: "./fonts/ibm-plex-mono-400-latin.woff2", weight: "400", style: "normal" }],
  variable: "--font-ibm-mono",
  display: "swap",
  preload: true,
});

export const metadata: Metadata = {
  metadataBase: new URL("https://news.voidvision.org"),
  // Fallback title/description for routes that do not set their own metadata.
  // The primary routes (/, /sources, /about, /ship, /onair, /history,
  // /weekly, /listen) each export a DISTINCT title + description + canonical.
  // /paper and /games set their own (both are live again). `keywords`
  // was removed 2026-08-09: search engines have ignored the meta keywords tag
  // for over a decade, so it was dead weight.
  title: "Void News. See through the void.",
  description:
    `One shared edition of the day's news from ${ROSTER_SOURCES_TEXT} sources, the same for every reader, its summaries checked against the reporting they were written from. No paywall. No feed tuned to you.`,
  authors: [{ name: "Void News" }],
  // The three podcast feeds, so a podcast app or a feed reader pointed at
  // any page discovers them. Resolved against metadataBase. The daily and
  // weekly XML are written by their pipelines; /listen carries the same
  // three addresses for people.
  alternates: {
    types: {
      "application/rss+xml": [
        { url: "/podcast-world.xml", title: "Void News: On Air" },
        { url: "/podcast-weekly.xml", title: "Void News: The Argument" },
        { url: "/podcast-history.xml", title: "Void News: History" },
      ],
    },
  },
  openGraph: {
    title: "Void News. See through the void.",
    description:
      `One shared edition of the day's news from ${ROSTER_SOURCES_TEXT} sources, the same for every reader, its summaries checked against the reporting they were written from. No paywall. No feed tuned to you.`,
    type: "website",
    siteName: "Void News",
    // Static site-wide share image. Per-story OG images (a generated card per
    // Deep Dive) are a Phase-2 follow-up, landing with the Deep Dive routes.
    images: [
      {
        url: `${BASE_PATH}/og-image.png`,
        width: 1200,
        height: 630,
        alt: "Void News. See through the void.",
        type: "image/png",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Void News. See through the void.",
    description:
      `One shared edition of the day's news from ${ROSTER_SOURCES_TEXT} sources, the same for every reader, its summaries checked against the reporting they were written from. No paywall. No feed tuned to you.`,
    images: [`${BASE_PATH}/og-image.png`],
  },
  icons: {
    icon: [
      { url: `${BASE_PATH}/favicon.svg`, type: "image/svg+xml" },
      { url: `${BASE_PATH}/favicon.ico`, sizes: "32x32" },
    ],
    apple: [
      { url: `${BASE_PATH}/apple-touch-icon.png`, sizes: "180x180", type: "image/png" },
    ],
  },
  manifest: `${BASE_PATH}/manifest.json`,
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#F0EBDD" },
    { media: "(prefers-color-scheme: dark)", color: "#1C1A17" },
  ],
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // Prerender the daily brief at build time so The Brief (TL;DR + Opinion) ships
  // in the served HTML instead of a client-only "Loading today's brief…". The
  // AudioProvider seeds its state with this and skips the first-mount refetch, so
  // first paint is deterministic (no React #418). Null degrades to client fetch.
  const initialBrief = await getInitialBrief();
  // The one masthead is mounted here, once, for every route. Its dateline is
  // the edition's build time, baked at build so server and client agree and
  // no page ever shows the viewer's clock as "as of".
  const feed = await fetchInitialFeed().catch(() => null);
  return (
    <html
      lang="en"
      data-mode="dark"
      className={`${playfair.variable} ${inter.variable} ${barlowCondensed.variable} ${ibmPlexMono.variable}`}
      suppressHydrationWarning
    >
      <head>
        {/* Preconnect to the void-api Worker (D1-backed ship board) — the only
            runtime data host now that reads are static JSON on this origin. */}
        <link rel="preconnect" href="https://void-api.aacrit.workers.dev" />
        <link rel="dns-prefetch" href="https://void-api.aacrit.workers.dev" />
        {/* Fonts loaded via next/font/local above — no additional font loads needed.
            Chomsky, IM Fell English, Old Standard TT, and Lora were removed:
            none are referenced in CSS. Saves 4 network requests. */}
        {/* CSP — UAT 2026-05-13 P1-2/P1-3:
            • frame-ancestors removed from <meta> (CSP3 ignores it via meta —
              must be sent as a response header). It now lives in
              `frontend/public/_headers` as `Content-Security-Policy:
              frame-ancestors 'none'`, which Cloudflare Pages honors.
            • connect-src now includes `wss://*.supabase.co` so Supabase
              Realtime websockets (used by /ship board) are not blocked.
            • 'unsafe-inline' on script-src covers the inline theme bootstrap
              below; upgrade to a sha256 hash if/when the inline body is frozen.
            • 'unsafe-eval' DROPPED (2026-08): the production static-export
              bundle never eval()s at runtime. This meta CSP and the header
              CSP in `_headers` must stay in lockstep because browsers enforce
              the INTERSECTION of every delivered policy.
            • X-Frame-Options retained as a belt-and-suspenders click-jacking
              guard while CSP frame-ancestors propagates via headers.
            • Cloudflare Web Analytics is NOT allowed (2026-11-20). The
              beacon the console reports blocked is injected by the Pages
              project's Web Analytics setting, not by this code, and /privacy
              says "We do not run analytics". Allowing it would make that page
              false; the fix is switching the setting off in the dashboard.
              This meta now matches the `_headers` policy exactly.
            No backend exists; the meta-CSP is the GH Pages fallback. CF Pages
            also gets the header from _headers (accumulates). */}
        <meta
          httpEquiv="Content-Security-Policy"
          content="default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; font-src 'self' data:; connect-src 'self' https://void-api.aacrit.workers.dev; media-src 'self' https:; base-uri 'self'; form-action 'self';"
        />
        <meta httpEquiv="X-Content-Type-Options" content="nosniff" />
        {/* X-Frame-Options is NOT valid via <meta> (Chrome logs a console
            error and it has no effect). It is set as a real HTTP header in
            frontend/public/_headers, so the meta tag is removed. */}
        <meta httpEquiv="Referrer-Policy" content="strict-origin-when-cross-origin" />
        {/* PWA: iOS standalone mode + Android install support */}
        <meta name="apple-mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
        <meta name="apple-mobile-web-app-title" content="Void News" />
        <meta name="mobile-web-app-capable" content="yes" />
        {/* iOS splash screens — solid #1C1A17, icon from manifest */}
        <link rel="apple-touch-startup-image" href={`${BASE_PATH}/splash-430x932.png`} media="(device-width: 430px) and (device-height: 932px) and (-webkit-device-pixel-ratio: 3) and (orientation: portrait)" />
        <link rel="apple-touch-startup-image" href={`${BASE_PATH}/splash-393x852.png`} media="(device-width: 393px) and (device-height: 852px) and (-webkit-device-pixel-ratio: 3) and (orientation: portrait)" />
        <link rel="apple-touch-startup-image" href={`${BASE_PATH}/splash-390x844.png`} media="(device-width: 390px) and (device-height: 844px) and (-webkit-device-pixel-ratio: 3) and (orientation: portrait)" />
        <link rel="apple-touch-startup-image" href={`${BASE_PATH}/splash-428x926.png`} media="(device-width: 428px) and (device-height: 926px) and (-webkit-device-pixel-ratio: 3) and (orientation: portrait)" />
        <link rel="apple-touch-startup-image" href={`${BASE_PATH}/splash-414x896.png`} media="(device-width: 414px) and (device-height: 896px) and (-webkit-device-pixel-ratio: 2) and (orientation: portrait)" />
        <link rel="apple-touch-startup-image" href={`${BASE_PATH}/splash-375x812.png`} media="(device-width: 375px) and (device-height: 812px) and (-webkit-device-pixel-ratio: 3) and (orientation: portrait)" />
        <link rel="apple-touch-startup-image" href={`${BASE_PATH}/splash-375x667.png`} media="(device-width: 375px) and (device-height: 667px) and (-webkit-device-pixel-ratio: 2) and (orientation: portrait)" />
        {/* theme-color comes from the `viewport` export above (and from the
            History and Weekly layouts, which wear their own paper). A second
            hand-written pair here doubled the metas until 2026-09-21. */}
        {/* Inline script to set theme + viewport before first paint — avoids flash */}
        <script
          dangerouslySetInnerHTML={{
            __html: `
              (function() {
                try {
                  var stored = localStorage.getItem('void-news-theme');
                  if (stored === 'light') {
                    document.documentElement.setAttribute('data-mode', 'light');
                  } else if (!stored && window.matchMedia('(prefers-color-scheme: light)').matches) {
                    document.documentElement.setAttribute('data-mode', 'light');
                  }
                } catch(e) {}
                // The first-visit note (components/FirstVisitNote.tsx) is in
                // the prerendered page; a returning reader's browser hides it
                // here, before first paint, so it never flashes or reflows.
                // Seen 12h ago or dismissed: hidden.
                try {
                  var fv = localStorage.getItem('void-news-first-visit');
                  if (fv && (fv === 'dismissed' || !(Date.now() - Number(fv) <= 43200000))) {
                    document.documentElement.setAttribute('data-fv-seen', '');
                  }
                } catch(e) {}
                var m = window.matchMedia('(max-width: 767px)').matches;
                document.documentElement.setAttribute('data-viewport', m ? 'mobile' : 'desktop');
                // Cards enter hidden and a client hook reveals them. If the
                // app never hydrates (a failed chunk, a blocked script), say
                // so on <html> and styles/animations.css shows every card.
                setTimeout(function() {
                  var h = document.documentElement;
                  if (!h.hasAttribute('data-hydrated')) h.setAttribute('data-no-hydrate', '');
                }, 4000);
              })();
              if ('serviceWorker' in navigator) {
                // updateViaCache:'none' forces the browser to bypass the HTTP
                // cache when checking sw.js for updates. The custom-domain
                // Cloudflare zone rewrites /sw.js to a 4h browser TTL (it caches
                // .js by default and _headers can't override that), which would
                // otherwise delay a new SW being picked up. 'none' fetches sw.js
                // fresh on every load so a new deploy's SW activates promptly.
                navigator.serviceWorker.register('${BASE_PATH}/sw.js', { updateViaCache: 'none' })
                  .then(function(reg) { reg.update(); })
                  .catch(function() {});
              }
            `,
          }}
        />
      </head>
      <body
        style={{
          fontFamily: "var(--font-structural)",
        }}
      >
        {/* Skip to content — accessibility */}
        <a
          href="#main-content"
          className="skip-to-content"
        >
          Skip to main content
        </a>
        <AudioProvider initialBrief={initialBrief}>
          {/* One masthead, one footer, every route. Sections skin them by
              accent (see components.css "Section skins"); they never mount
              their own. The banner sits BELOW the masthead and only shows
              from the second visit on. */}
          <NavBar
            editionBuiltAt={feed?.builtAt ?? null}
            editionDateline={feed?.editionDateline}
          />
          <ExperimentalBanner />
          {children}
          <Footer />
          <MobileNav editionBuiltAt={feed?.builtAt ?? null} />
        </AudioProvider>
      </body>
    </html>
  );
}
