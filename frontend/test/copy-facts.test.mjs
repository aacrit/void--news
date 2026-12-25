/* Self-descriptive copy must agree with the data it describes.
 *
 * The site said "50 stories" in six places for two weeks after the feed became
 * 20 on 2026-09-07, including the press page's boilerplate labelled "Copy it as
 * written" for journalists to quote. The homepage was correct throughout,
 * because it reads frontend/config/feed.json; the prose was wrong, because it
 * did not.
 *
 * feedConfig.ts already carried the warning ("Never restate these numbers as
 * literals in a component") and the prose restated them anyway. A warning in a
 * header is not a control. This is.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOT = new URL("..", import.meta.url).pathname;
const fail = [];
const ok = (name, cond, detail = "") =>
  cond ? console.log(`PASS  ${name}`) : fail.push(`${name}${detail ? ": " + detail : ""}`);

const cfg = JSON.parse(readFileSync(join(ROOT, "config/feed.json"), "utf8"));
const sources = JSON.parse(readFileSync(join(ROOT, "../data/sources.json"), "utf8"));
const sourceRows = Array.isArray(sources) ? sources : sources.sources;

function walk(dir) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (f === "node_modules" || f === ".next") return [];
    return statSync(p).isDirectory() ? walk(p) : p.endsWith(".ts") || p.endsWith(".tsx") ? [p] : [];
  });
}
const files = walk(join(ROOT, "app"));
const read = (p) => readFileSync(p, "utf8");

// 1. No component may restate the feed size as a literal in prose. The numbers
//    that drifted were always the ones written out by hand.
//
//    The first regex here matched "50 stories" and "top 50" only, and the press
//    page kept "<div>50</div> <div>Stories in one daily edition</div>" and "The
//    fifty most important stories" for two weeks under a heading telling
//    journalists to copy it as written (brand audit 2026-09-21, F-01). On the
//    pages whose job is to describe the site, the old values may not appear
//    within reach of "stories" at all, across tags and line breaks. Comments
//    are stripped first: a stale comment is a lie to the next engineer, not to
//    a reader, and belongs to a different check.
const OLD_FEED_SIZES = "50|fifty";
const SELF_DESCRIBING = ["app/press", "app/about", "app/components/about",
                         "app/layout.tsx", "app/page.tsx"].map((d) => join(ROOT, d));
const uncommented = (txt) =>
  txt.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
const stale = files.filter((p) => {
  const txt = uncommented(read(p));
  if (new RegExp(`\\b(?:${OLD_FEED_SIZES})\\s+stories\\b|\\btop\\s+(?:${OLD_FEED_SIZES})\\b`, "i").test(txt)) return true;
  if (!SELF_DESCRIBING.some((d) => p === d || p.startsWith(d + "/"))) return false;
  return new RegExp(`\\b(?:${OLD_FEED_SIZES})\\b[\\s\\S]{0,120}?\\bstories\\b`, "i").test(txt)
      || new RegExp(`\\bstories\\b[\\s\\S]{0,60}?\\b(?:${OLD_FEED_SIZES})\\b`, "i").test(txt);
});
ok("no component restates the feed size in prose",
   stale.length === 0, stale.map((p) => p.replace(ROOT, "")).join(", "));

// 2. The source and country counts the copy states must match the roster.
//
//    Two widenings, 2026-09-22. The pattern was /1,?0\d\d/, which matches only
//    1000-1099 and would have SILENTLY STOPPED MATCHING the day the roster
//    passed 1,099: a gate that quietly stops asserting is worse than no gate.
//    And the scan covered app/ only, while frontend/public/manifest.json is
//    SERVED and carries the same sentence, so the count a browser installs the
//    app with was never checked. Both fixed here.
const countries = new Set(sourceRows.map((s) => s.country).filter(Boolean));
const MANIFEST = join(ROOT, "public/manifest.json");
const scanned = [...files, MANIFEST];
for (const p of scanned) {
  //  Comments are stripped, as in check 1 and for the same reason: a stale
  //  comment lies to the next engineer, not to a reader. Two files quote
  //  "1,016 sources" on purpose, to record why the number stopped being
  //  written out (lib/ogCard.tsx and lib/rosterConfig.ts), and a gate that
  //  fails on its own explanation teaches people to delete explanations.
  const txt = uncommented(read(p));
  for (const m of txt.matchAll(/\b(\d{1,2},?\d{3})\s+sources\b/g)) {
    ok(`${p.replace(ROOT, "")} source count`,
       Number(m[1].replace(",", "")) === sourceRows.length,
       `copy says ${m[1]}, roster holds ${sourceRows.length}`);
  }
  for (const m of txt.matchAll(/\b(\d{2,3})\s+countries\b/g)) {
    ok(`${p.replace(ROOT, "")} country count`,
       Number(m[1]) === countries.size,
       `copy says ${m[1]}, roster holds ${countries.size}`);
  }
}

// 3. The About page's ranking chart must sum to 100. It summed to 94: it had
//    perspective diversity at 6% where the engine uses 9%, and omitted the 3%
//    velocity term entirely, so two live pages disagreed about the same number
//    and one was provably wrong against importance_ranker.py.
const dataTs = read(join(ROOT, "app/film/data.ts"));
const block = dataTs.split("RANKING_SIGNALS")[1]?.split("];")[0] ?? "";
const weights = [...block.matchAll(/weight:\s*(\d+)/g)].map((m) => Number(m[1]));
const total = weights.reduce((a, b) => a + b, 0);
ok("ranking weights sum to 100", total === 100, `they sum to ${total}`);

// 4. The weights must match the engine, which is the only source of truth.
const ranker = readFileSync(join(ROOT, "../pipeline/ranker/importance_ranker.py"), "utf8");
const formula = ranker.split("headline_rank = (")[1]?.split(")")[0] ?? "";
const engine = [...formula.matchAll(/\*\s*0\.(\d+)/g)].map((m) => Number(m[1].padEnd(2, "0")));
ok("ranking weights match the engine",
   JSON.stringify([...weights].sort((a, b) => a - b)) ===
   JSON.stringify([...engine].sort((a, b) => a - b)),
   `copy ${[...weights].sort((a,b)=>a-b)} vs engine ${[...engine].sort((a,b)=>a-b)}`);

// 5. No em dash, no en dash, and no kill-list word in anything the frontend
//    renders. Three live components shipped "Sources disagree significantly",
//    "differ significantly" and "notably more sensational" for months: the
//    editorial standard runs on pipeline card text, and verify_production.py
//    reads the served homepage, where those strings appear only after a click.
//    Nothing read the source. This does.
//
//    Scanned: the source with comments and regex literals removed, which
//    leaves exactly the two things that reach a reader, JSX text nodes and
//    string literals, plus identifiers (which never carry a dash anyway).
//    A comment may say what it likes; a regex that STRIPS dashes has to be
//    able to spell one (app/lib/summaryHygiene.ts).
//
//    History is scanned too since 2026-09-21 (its era ranges, hooks and
//    aria-labels lost their dashes, brand audit F-09).
const SCAN_SKIP_DIRS = new Set(["revolt", "ig", "node_modules", ".next"]);
// Files that CONSUME dashes rather than render them: history/stats.ts parses
// "1914-1918" style ranges through a RegExp built from a template literal, so
// its character classes have to be able to spell both dashes.
const SCAN_SKIP_FILES = new Set(["stats.ts"]);
/* A dash the reader sees is a dash, however it was spelled in the source. The
   literal characters below were the only forms checked until 2026-09-21, so
   three rendered dashes shipped past this gate: "\u2013" as the chapter-rail
   placeholder in three player surfaces, and &mdash; as the wire separator in
   ComparativeView. Every escape that resolves to one of the two banned
   characters is named here now, so the next one cannot pass by being written
   differently. */
const KILL = [
  ["em dash (U+2014)", /—/],
  ["en dash (U+2013)", /–/],
  ["escaped em dash (\\u2014, \\x{2014}, &mdash;, &#8212;, &#x2014;)",
    /\\u\{?2014\}?|\\x\{2014\}|&mdash;|&#8212;|&#x2014;/i],
  ["escaped en dash (\\u2013, \\x{2013}, &ndash;, &#8211;, &#x2013;)",
    /\\u\{?2013\}?|\\x\{2013\}|&ndash;|&#8211;|&#x2013;/i],
  ["significantly", /\bsignificantly\b/i],
  ["notably", /\bnotably\b/i],
  ["it should be noted", /\bit\s+should\s+be\s+noted\b/i],
  ["interestingly", /\binterestingly\b/i],
  ["crucially", /\bcrucially\b/i],
];

function scanFiles(dir) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return SCAN_SKIP_DIRS.has(f) ? [] : scanFiles(p);
    if (!/\.tsx?$/.test(f)) return [];
    if (/^mock/i.test(f) || /\.test\./.test(f) || SCAN_SKIP_FILES.has(f)) return [];
    return [p];
  });
}

/* Blank out comments and regex literals, keep everything else on its own line
   so a hit still reports a usable line number. Quote-aware, so a "//" inside a
   string is not a comment and a "/" after an identifier is division, not the
   start of a regex. */
function strippable(src) {
  let out = "";
  let prev = "";           // last significant code character
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    const c2 = src[i + 1];
    if (c === "/" && c2 === "/") {
      while (i < src.length && src[i] !== "\n") i++;
      continue;
    }
    if (c === "/" && c2 === "*") {
      i += 2;
      while (i < src.length && !(src[i] === "*" && src[i + 1] === "/")) {
        if (src[i] === "\n") out += "\n";
        i++;
      }
      i += 2;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") {
      const q = c;
      out += c;
      i++;
      while (i < src.length) {
        if (src[i] === "\\") { out += src[i] + (src[i + 1] ?? ""); i += 2; continue; }
        out += src[i];
        if (src[i] === q) { i++; break; }
        i++;
      }
      prev = q;
      continue;
    }
    // A regex literal, not division: "/" may only open one where a value may
    // begin. After an identifier, a number, ")" or "]" it is division.
    if (c === "/" && !/[A-Za-z0-9_$)\]'"`]/.test(prev)) {
      i++;
      while (i < src.length && src[i] !== "\n") {
        if (src[i] === "\\") { i += 2; continue; }
        if (src[i] === "[") { while (i < src.length && src[i] !== "]" && src[i] !== "\n") i++; }
        if (src[i] === "/") { i++; break; }
        i++;
      }
      while (i < src.length && /[dgimsuvy]/.test(src[i])) i++;
      prev = ")";
      continue;
    }
    out += c;
    if (!/\s/.test(c)) prev = c;
    i++;
  }
  return out;
}

const dirty = [];
for (const p of scanFiles(join(ROOT, "app"))) {
  strippable(read(p)).split("\n").forEach((line, n) => {
    for (const [label, re] of KILL) {
      if (re.test(line)) dirty.push(`${p.replace(ROOT, "")}:${n + 1} [${label}] ${line.trim().slice(0, 90)}`);
    }
  });
}
ok("no dash or kill-list word in frontend source copy", dirty.length === 0,
   "\n      " + dirty.slice(0, 12).join("\n      "));

// S. One spelling for the middle of the scale (CEO 2026-12-25: "center", US).
//    The lean labels read "Center-Left" while the card counts, the Bench, the
//    Weekly bias report and /standards printed "centre", "centre left" and
//    "left of centre", so one story card carried both spellings. Refused in
//    string literals and JSX text (the stripped source, as above). An
//    unquoted object key (`centre: "Pragmatic"`, lib/opinionLens.ts reading a
//    stored value) and a property access (`.centre`) are identifiers, not copy.
const CENTRE = /\bcentre\b/i;
const centreHits = (line) => CENTRE.test(line.replace(/^\s*centre\s*:/i, "").replace(/\.centre\b/gi, ""));
ok("planted: the UK spelling in copy is refused",
   centreHits('const wing = `${side} of centre`;') && centreHits("<span>Centre</span>")
   && centreHits('  articles exactly at the centre.') && centreHits('"center-left": "centre left",')
   && !centreHits('  centre: "Pragmatic",') && !centreHits("x.centre + 1")
   && !centreHits('const wing = `${side} of center`;'));
const centreCopy = [];
for (const p of scanFiles(join(ROOT, "app"))) {
  strippable(read(p)).split("\n").forEach((line, n) => {
    if (centreHits(line)) centreCopy.push(`${p.replace(ROOT, "")}:${n + 1} ${line.trim().slice(0, 90)}`);
  });
}
ok('no "centre" in frontend copy (US "center")', centreCopy.length === 0,
   "\n      " + centreCopy.slice(0, 12).join("\n      "));

// N-1. A count written as a quoted literal beside its label in a data object.
//    /about's numbers strip served "50 top stories" for weeks after the feed
//    moved to 20, from `{ value: "50", label: "top stories" }` in film/data.ts:
//    check 1 reads prose, and a value and its label in separate fields are
//    not prose. A value literal next to a story, source or country label must
//    come from the config.
const literalCounts = files.flatMap((p) => {
  const t = uncommented(read(p));
  const out = [];
  const re = /value:\s*["'`](\d[\d,]*)["'`]\s*,\s*label:\s*["'`][^"'`]*\b(stor(?:y|ies)|sources?|countr(?:y|ies))\b/gi;
  let m;
  while ((m = re.exec(t))) out.push(`${p.replace(ROOT, "")}:${t.slice(0, m.index).split("\n").length} "${m[1]}" ${m[2]}`);
  return out;
});
ok("no count of stories, sources or countries is a hand-written value literal",
   literalCounts.length === 0, literalCounts.join(", "));

// 3. "Blend" in methodology copy (P1-10, 2026-10-02). The engine is not a
//    weighted blend of outlet and words: it is the outlet's baseline plus a
//    BOUNDED shift, 10 points at most on a rated outlet (CLAUDE.md, "Bias
//    scoring weighs BOTH outlet and text"). /about said "length-adaptive blend
//    of the article's words with the outlet's historical baseline" and
//    /sources "blended with each outlet's historical baseline" after that was
//    corrected everywhere else. On the pages that describe the method, the
//    word may not appear at all, in any form.
const METHOD_COPY = [...SELF_DESCRIBING, join(ROOT, "app/film"), join(ROOT, "app/sources")];
const blended = files.flatMap((p) => {
  if (!METHOD_COPY.some((d) => p === d || p.startsWith(d + "/"))) return [];
  const t = uncommented(read(p));
  const out = [];
  const re = /\bblend(?:ed|s|ing)?\b/gi;
  let m;
  while ((m = re.exec(t))) out.push(`${p.replace(ROOT, "")}:${t.slice(0, m.index).split("\n").length} "${m[0]}"`);
  return out;
});
ok("no methodology copy calls the lean score a blend", blended.length === 0, blended.join(", "));

// N. A number glued to the next word in the served HTML. JSX text that opens
//    with a space right after an expression AND carries an HTML entity later in
//    the same run loses that leading space in the compiled output: /about served
//    "Every score on all 6axes" and /sources "under 150words" (2026-09-26, found
//    by reading the built HTML: `6<!-- -->axes`). Write the space as {" "}.
const glued = files.flatMap((p) => {
  const t = read(p);
  const out = [];
  const re = /\}( [A-Za-z0-9][^{}<>]*?&[a-z]+;)/g;
  let m;
  while ((m = re.exec(t))) out.push(`${p.replace(ROOT, "")}:${t.slice(0, m.index).split("\n").length}`);
  return out;
});
ok("no JSX text run opens with a bare space after an expression and holds an entity",
   glued.length === 0, glued.join(", "));

// O. The Argument's cadence typed by hand. /audio and /press printed
//    "Sundays" over five Sundays with no recording (Issues 33 to 37); the label
//    is read from the issues by lib/weeklyAudio.argumentCadence (CEO
//    2026-12-07, Weekly audio paused through the freeze).
const sundays = files.flatMap((p) => {
  const t = read(p);
  const out = [];
  const re = /cadence:\s*"Sundays"|The Argument on Sundays/g;
  let m;
  while ((m = re.exec(t))) out.push(`${p.replace(ROOT, "")}:${t.slice(0, m.index).split("\n").length}`);
  return out;
});
ok("The Argument's cadence is read from the issues, never typed", sundays.length === 0, sundays.join(", "));

// P. A cut called "confirmed wrong" on /standards (2026-12-24, fable3 A2).
//    The page said "6 lines confirmed wrong and cut" while the final check's
//    name test was wrong 10 times in 10 where the source could be read: the
//    check cuts what it cannot MATCH to the sources, which is not proof that a
//    line was false. Refused in the page's copy and in the module it reads.
//    The one sentence allowed is F-1's own floor, which is about what SHIPPED
//    ("on a shipped story is confirmed wrong"), not about a cut. The served
//    page is held to the same rule by scripts/verify_sections.py ST-06.
const CONFIRMED_WRONG = /\bconfirm(?:s|ed)?\s+(?:as\s+)?wrong\b/i;
const F1_ALLOWED = /on a shipped story is confirmed wrong/i;
const confirmedWrongHits = (text) =>
  text.replace(/\s+/g, " ").split(/(?<=[.!?])\s+|["`]\s*[,:)]/)
    .filter((s) => CONFIRMED_WRONG.test(s) && !F1_ALLOWED.test(s));
ok("planted: a cut called confirmed wrong is refused",
   confirmedWrongHits("6 lines confirmed wrong and cut, from these stories.").length === 1
   && confirmedWrongHits("A sentence it confirms as\n wrong is cut.").length === 1);
ok("planted: F-1's own floor sentence is allowed",
   confirmedWrongHits("No number, quotation or change of subject on a shipped story is confirmed wrong").length === 0);
const STANDARDS_COPY = [join(ROOT, "app/standards"), join(ROOT, "app/lib/standards.ts")];
const calledWrong = files.flatMap((p) => {
  if (!STANDARDS_COPY.some((d) => p === d || p.startsWith(d + "/"))) return [];
  return confirmedWrongHits(uncommented(read(p))).map((s) => `${p.replace(ROOT, "")}: "${s.trim().slice(0, 80)}"`);
});
ok("/standards never calls a cut confirmed wrong", calledWrong.length === 0, calledWrong.join(", "));

// Q. The daily Opinion's lens named three ways (UX audit 2026-12-24, N2): the
//    home banner "Conservative", /onair "Right" (a rung of the outlet lean
//    ladder) and the On Air panel the raw "right". lib/opinionLens.ts is the
//    one map; no component may compare opinion_lean to a word or print it raw.
//    The vocabulary is a pending CEO decision and changes in that file only.
//    A class name built from the key (`fp__bcast-lean--${lean}`) is not a label.
const LENS_INLINE = /opinion_lean\s*===\s*["'`]\w+["'`]\s*\?\s*["'`][A-Z]|(?<!\$)\{\s*(?:brief|ep|b)\??\.opinion_lean\s*\}/;
ok("planted: an inline lens label is refused",
   LENS_INLINE.test('brief.opinion_lean === "left" ? "Progressive"') && LENS_INLINE.test("<span>{brief.opinion_lean}</span>")
   && !LENS_INLINE.test("opinionLensLabel(brief.opinion_lean)")
   && !LENS_INLINE.test('className={`fp__bcast-lean--${brief.opinion_lean}`}')
   && !LENS_INLINE.test('brief.opinion_lean === "left" ? "skb-lean--left"'));
const lensInline = files.flatMap((p) => {
  if (p.includes("/app/weekly/") || p.endsWith("/lib/opinionLens.ts")) return [];
  return strippable(read(p)).split("\n").flatMap((line, n) =>
    LENS_INLINE.test(line) ? [`${p.replace(ROOT, "")}:${n + 1}`] : []);
});
ok("the Opinion's lens is named by lib/opinionLens.ts alone", lensInline.length === 0, lensInline.join(", "));
/* Q-2. The vocabulary (CEO 2026-12-25): Progressive, Pragmatic, Conservative.
   The On Air episode list printed `ep.opinion_lean[0].toUpperCase()`, a bare
   "R", which the pattern above did not see; a lens cut to its initial, or
   any other set of words in the map, fails here. */
const LENS_INITIAL = /opinion_lean\??\.?\[0\]|opinion_lean\??\.(?:charAt|slice|substring|at)\(/;
ok("planted: a lens cut to its initial is refused",
   LENS_INITIAL.test("{ep.opinion_lean[0].toUpperCase()}") && LENS_INITIAL.test("brief.opinion_lean?.charAt(0)")
   && LENS_INITIAL.test("ep.opinion_lean?.[0]") && !LENS_INITIAL.test("opinionLensLabel(ep.opinion_lean)"));
const lensInitial = files.flatMap((p) => strippable(read(p)).split("\n").flatMap((line, n) =>
  LENS_INITIAL.test(line) ? [`${p.replace(ROOT, "")}:${n + 1}`] : []));
ok("no surface prints the lens as an initial", lensInitial.length === 0, lensInitial.join(", "));
const lensMod = await import(join(ROOT, "app/lib/opinionLens.ts")).catch(() => null);
const LENS_WORDS = { left: "Progressive", center: "Pragmatic", right: "Conservative" };
const lensSrc = strippable(read(join(ROOT, "app/lib/opinionLens.ts")));
const lensValues = [...lensSrc.matchAll(/^\s*["']?\w+["']?\s*:\s*["'`]([^"'`]*)["'`]/gm)].map((m) => m[1]);
ok("the lens map names exactly Progressive, Pragmatic, Conservative",
   lensValues.length > 0 && lensValues.every((v) => Object.values(LENS_WORDS).includes(v))
   && Object.values(LENS_WORDS).every((v) => lensValues.includes(v))
   && (!lensMod || Object.entries(LENS_WORDS).every(([k, v]) => lensMod.opinionLensLabel(k) === v)),
   JSON.stringify(lensValues));

// R. A daily read of the whole roster. /about said "Every day Void reads
//    1,061 sources" while hundreds of its feeds were paused (broken or
//    blocked); /sources prints the measured count that reported. Copy may
//    state the roster's size, never that all of it is read each day.
const READS_ROSTER = /\breads\s+\$\{\s*(?:SOURCE_TIERS|ROSTER|roster)[\w.]*total|\breads\s+(?:all\s+)?1,?\d{3}\s+sources\b/i;
ok("planted: a daily read of the whole roster is refused",
   READS_ROSTER.test("Every day Void reads ${SOURCE_TIERS.total.toLocaleString()} sources")
   && !READS_ROSTER.test("Void's roster holds ${SOURCE_TIERS.total.toLocaleString()} sources"));
const readsRoster = files.flatMap((p) => strippable(read(p)).split("\n").flatMap((line, n) =>
  READS_ROSTER.test(line) ? [`${p.replace(ROOT, "")}:${n + 1}`] : []));
ok("no copy says the whole roster is read every day", readsRoster.length === 0, readsRoster.join(", "));

if (fail.length) {
  console.error("\n" + fail.map((f) => `FAIL  ${f}`).join("\n"));
  console.error(`\n${fail.length} copy-fact failure(s)`);
  process.exit(1);
}
console.log(`\nPASS  self-descriptive copy agrees with ${sourceRows.length} sources, ${countries.size} countries, feed of ${cfg.displayed}`);
