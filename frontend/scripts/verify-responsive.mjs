/* ===========================================================================
   verify-responsive.mjs: nothing may exceed the viewport, sticky must stick,
   and no two boxes in the masthead may overlap.

   Two defects shipped on the History page and neither was visible by reading
   the CSS:

   1. The spine overflowed by exactly four column gaps at phone widths. The
      text track is min(--hist-measure, 100%), so below the measure it claimed
      the whole content box and the gaps had nowhere to go. A full-bleed rest
      measured 438px against a 390px viewport. It did not scroll, it CROPPED,
      because an ancestor clipped it.
   2. `position: sticky` had never held on any History page. Four ancestors
      set `overflow-x: hidden`, and `hidden` establishes a scroll container,
      which kills sticky in every descendant. The rail sat at y = -3130.

   Both were hidden BY the clipping, which is why this gate neutralises
   overflow before it measures (measureOverflow in lib/headless.mjs, which
   also documents the two traps: never file://, never `playwright install`).

   Run:  cd frontend && node scripts/verify-responsive.mjs
   Needs: a completed `next build`.
   =========================================================================== */
import { readBasePath, serve, launchChromium, isStyled, measureOverflow } from "./lib/headless.mjs";

const BASE = await readBasePath();
const PORT = 8899;
const WIDTHS = [390, 768, 1024, 1440];

/* Pages that carry the layouts most likely to break: the Hearing's named-line
   grid, the History landing, the weekly's measure, the feed, and the
   Standards tables and trend chart. */
const PAGES = [
  "/history/partition-of-india/",
  "/history/",
  "/paper/",
  "/weekly/",
  "/standards/",
  "/",
];

const failures = [];
const note = (s) => console.log(s);

const server = await serve(BASE, PORT);
const browser = await launchChromium();

for (const path of PAGES) {
  note(`\n${path}`);
  for (const width of WIDTHS) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await page.goto(`http://localhost:${PORT}${BASE}${path}`, { waitUntil: "networkidle" });
    await page.waitForTimeout(250);

    if (!(await isStyled(page))) {
      failures.push(`${path} @${width}: no stylesheet loaded, measurement is meaningless`);
      await page.close();
      continue;
    }

    const r = await measureOverflow(page);
    if (r.sw > r.vw + 1) {
      failures.push(`${path} @${width}: document is ${r.sw - r.vw}px wider than the viewport`);
      note(`  [FAIL] ${width}px: scrollWidth ${r.sw} vs viewport ${r.vw} (+${r.sw - r.vw})`);
      r.culprits.forEach((c) => note(`           ${c}`));
    } else {
      note(`  [ok]   ${width}px: scrollWidth ${r.sw} == viewport, clipping neutralised`);
    }
    await page.close();
  }
}

/* Sticky must actually stick. A rail that never pinned looked identical to
   one that did, from the CSS. The masthead is the one mounted in
   app/layout.tsx (.nav-header); the History topbar it used to look for was
   deleted on 2026-09-21, and a selector that matches nothing skips forever. */
note("\nsticky");
for (const width of [1024, 1440]) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  await page.goto(`http://localhost:${PORT}${BASE}/history/partition-of-india/`, { waitUntil: "networkidle" });
  await page.evaluate(() => window.scrollTo(0, 4000));
  await page.waitForTimeout(350);
  const tops = await page.evaluate(() => {
    const at = (s) => {
      const el = document.querySelector(s);
      return el ? Math.round(el.getBoundingClientRect().top) : null;
    };
    return { rail: at(".hist-rail-slot") ?? at(".hist-rail"), masthead: at(".nav-header") };
  });
  for (const [name, top] of Object.entries(tops)) {
    if (top === null) { note(`  [skip] ${width}px ${name} not on this page`); continue; }
    /* Pinned means "still in the viewport after scrolling 4000px". An element
       that scrolled away reads as a large negative number. */
    if (top < 0 || top > 400) {
      failures.push(`sticky @${width}: ${name} did not stick, top=${top}`);
      note(`  [FAIL] ${width}px ${name} top=${top}: it scrolled away`);
    } else {
      note(`  [ok]   ${width}px ${name} top=${top}`);
    }
  }
  await page.close();
}

/* The masthead: no two of its boxes may overlap, and the dateline may not be
   clipped. From 1024 to about 1150 the section nameplate was drawn over
   "Audio" and "History" on seven routes, and at 1440 the dateline served
   "AS OF 1:0..." (UX audits 2026-12-20 and 12-24, F1 and F9; 1280 and 1600
   added because the dateline clipped there too). Neither was
   overflow, so the check above could not see it: this one compares the boxes
   pairwise. A box counts only when it is rendered (display, visibility and a
   non-zero size); an overlap under 1px is rounding. */
const MASTHEAD_WIDTHS = [1024, 1100, 1180, 1280, 1440, 1600];
const MASTHEAD_PAGES = ["/", "/paper/", "/audio/", "/onair/", "/weekly/", "/history/",
  "/history/partition-of-india/", "/sources/", "/standards/"];
note("\nmasthead");
for (const path of MASTHEAD_PAGES) {
  for (const width of MASTHEAD_WIDTHS) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await page.goto(`http://localhost:${PORT}${BASE}${path}`, { waitUntil: "networkidle" });
    await page.waitForTimeout(250);
    const r = await page.evaluate(() => {
      const SEL = [".nav-logo", ".nav-nameplate", ".exp-badge", ".nav-tagline",
        ".nav-dateline-line", ".nav-sections a.nav-page", ".nav-pages a.nav-page",
        ".nav-search-btn", ".theme-toggle"];
      const seen = new Set();
      const boxes = [];
      for (const sel of SEL) {
        for (const el of document.querySelectorAll(`.nav-header ${sel}`)) {
          if (seen.has(el)) continue;
          seen.add(el);
          const cs = getComputedStyle(el);
          const b = el.getBoundingClientRect();
          if (cs.display === "none" || cs.visibility === "hidden" || b.width < 1 || b.height < 1) continue;
          const name = (el.textContent || el.getAttribute("aria-label") || el.className).trim().slice(0, 24);
          boxes.push({ name: `${sel.split(" ")[0]}(${name})`, b: { l: b.left, r: b.right, t: b.top, bo: b.bottom } });
        }
      }
      const hits = [];
      for (let i = 0; i < boxes.length; i++) {
        for (let j = i + 1; j < boxes.length; j++) {
          const a = boxes[i].b, c = boxes[j].b;
          const w = Math.min(a.r, c.r) - Math.max(a.l, c.l);
          const h = Math.min(a.bo, c.bo) - Math.max(a.t, c.t);
          if (w > 1 && h > 1) hits.push(`${boxes[i].name} x ${boxes[j].name} ${Math.round(w)}px`);
        }
      }
      const dl = document.querySelector(".nav-header .nav-dateline-line");
      const clipped = dl && getComputedStyle(dl).display !== "none" && dl.scrollWidth > dl.clientWidth + 1
        ? `dateline clipped: ${dl.scrollWidth}px of text in ${dl.clientWidth}px` : null;
      return { n: boxes.length, hits, clipped };
    });
    const bad = [...r.hits, ...(r.clipped ? [r.clipped] : [])];
    if (r.n < 3) {
      failures.push(`masthead ${path} @${width}: only ${r.n} box(es) found, the selectors no longer match`);
      note(`  [FAIL] ${path} ${width}px: ${r.n} masthead boxes found`);
    } else if (bad.length) {
      failures.push(`masthead ${path} @${width}: ${bad.join("; ")}`);
      note(`  [FAIL] ${path} ${width}px: ${bad.join("; ")}`);
    } else {
      note(`  [ok]   ${path} ${width}px: ${r.n} boxes, none overlap, dateline whole`);
    }
    await page.close();
  }
}

await browser.close();
server.close();

if (failures.length) {
  console.log(`\nFAIL  ${failures.length} responsive check(s)`);
  failures.forEach((f) => console.log(`  - ${f}`));
  process.exit(1);
}
console.log(`\nPASS  ${PAGES.length} page(s) x ${WIDTHS.length} width(s): nothing exceeds the viewport, sticky sticks, and the masthead's boxes do not overlap`);
