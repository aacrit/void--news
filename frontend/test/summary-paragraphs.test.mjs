/* ===========================================================================
   summary-paragraphs.test.mjs: the Deep Dive's paragraphs never change a word.

   lib/summaryParagraphs.ts splits a one-string summary into a lede and
   paragraphs in the renderer. Because it touches every story's text, the
   control runs over the REAL summaries: today's feed and the whole printed
   archive (build-data/feed.json, the build-data/archive/ shards).

     - joined back with single spaces, the paragraphs ARE the input with its
       whitespace runs collapsed, exactly (Rule 1: a split may read badly, it
       may never change the text);
     - no break directly after an abbreviation or an initial ("U.S.", "Dr.",
       "Ihor M."), and none inside an open quotation;
     - a summary over 120 words gets at least two paragraphs;
     - no body paragraph (after the lede) is under 25 words;
     - a protected range (a disputed-claim mark) is never split.
   Also: splitSummaryForCard shows whole sentences and keeps the rest.
   =========================================================================== */
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, readFileSync, writeFileSync, existsSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { createRequire } from "node:module";

const ROOT = resolve(import.meta.dirname, "..");
const out = mkdtempSync(join(tmpdir(), "void-paras-"));
let failures = 0;
function check(name, cond, detail = "") {
  if (cond) return;
  failures += 1;
  if (failures <= 25) console.log(`FAIL  ${name}${detail ? `: ${detail}` : ""}`);
}

execFileSync("npx", ["tsc", join(ROOT, "app/lib/summaryParagraphs.ts"), join(ROOT, "app/lib/utils.ts"),
  join(ROOT, "app/lib/archiveStore.ts"),
  "--outDir", out, "--module", "es2022", "--target", "es2022",
  "--moduleResolution", "bundler", "--skipLibCheck"], { stdio: "inherit" });
/* The sources import each other without extensions (the bundler resolves
   them); Node's ESM loader does not, so the compiled files get ".js". */
for (const dir of [out, join(out, "lib"), join(out, "app/lib")]) {
  if (!existsSync(dir)) continue;
  for (const f of readdirSync(dir).filter((x) => x.endsWith(".js"))) {
    const p = join(dir, f);
    writeFileSync(p, readFileSync(p, "utf8").replace(/(from\s+["']\.\/[\w-]+)(["'])/g, "$1.js$2"));
  }
}
const find = (name) => {
  for (const p of [join(out, name), join(out, "lib", name), join(out, "app/lib", name)]) if (existsSync(p)) return p;
  throw new Error(`compiled ${name} not found under ${out}`);
};
const { summaryParagraphs, endsOnAbbreviation } = await import(pathToFileURL(find("summaryParagraphs.js")).href);
const { splitSummaryForCard } = await import(pathToFileURL(find("utils.js")).href);

const collapse = (s) => s.replace(/\s+/g, " ").trim();
const words = (s) => (s.match(/\S+/g) ?? []).length;

const summaries = [];
const store = await import(pathToFileURL(find("archiveStore.js")).href);
const BUILD_DATA = join(ROOT, "build-data");
const sources = [];
if (existsSync(join(BUILD_DATA, "feed.json"))) {
  sources.push(JSON.parse(readFileSync(join(BUILD_DATA, "feed.json"), "utf8")).clusters ?? []);
}
if (store.archivePresent(BUILD_DATA)) sources.push(store.readArchiveRows(BUILD_DATA));
for (const rows of sources) {
  for (const r of rows) if (typeof r.summary === "string" && r.summary.trim()) summaries.push(r.summary);
}
check("there are real summaries to test", summaries.length > 20, `${summaries.length}`);

/* A break after an abbreviation is judged by the splitter's OWN list
   (summaryParagraphs.ABBREV_TOKEN, a whole token), not by a word-boundary
   regex: that one read the "May" of "mid-May." as a short capitalised
   abbreviation and failed a real sentence end (2026-12-24, fable3 A7). */
check("planted: a paragraph ending \"mid-May.\" is a sentence end", !endsOnAbbreviation("The talks resume in mid-May."));
check("planted: a paragraph ending \"Dr.\" breaks after an abbreviation", endsOnAbbreviation("The statement was read by Dr."));
check("planted: a paragraph ending \"U.S.\" breaks after an abbreviation", endsOnAbbreviation("Troops left the U.S."));
let split = 0;
for (const s of summaries) {
  const { paragraphs, offsets } = summaryParagraphs(s);
  check("text unchanged", collapse(paragraphs.join(" ")) === collapse(s), s.slice(0, 60));
  check("offsets point at their paragraphs", paragraphs.every((p, i) => s.slice(offsets[i], offsets[i] + p.length) === p), s.slice(0, 60));
  for (let i = 0; i < paragraphs.length - 1; i++) {
    const p = paragraphs[i];
    check("no break after an abbreviation or initial", !endsOnAbbreviation(p), p.slice(-30));
    const upto = s.slice(0, offsets[i] + p.length);
    const straight = (upto.match(/"/g) ?? []).length % 2 === 1;
    const curly = (upto.match(/“/g) ?? []).length > (upto.match(/”/g) ?? []).length;
    check("no break inside a quotation", !straight && !curly, p.slice(-40));
  }
  if (words(s) > 120) check("long summaries get paragraphs", paragraphs.length >= 2, `${words(s)} words, ${paragraphs.length} paragraph`);
  paragraphs.forEach((p, i) => {
    // The lede (paragraph 0) is short by design: one sentence, or two when
    // the first is under 15 words. Only the body paragraphs have a floor.
    if (paragraphs.length > 1 && i > 0) check("no stub paragraph", words(p) >= 25, `${words(p)} words: ${p.slice(0, 50)}`);
  });
  if (paragraphs.length > 1) split += 1;
}

// Planted cases.
const planted = "The U.S. Senate met on Thursday. " + "Senators debated the measure at length and in detail today. ".repeat(12) + "Dr. Smith said \"The vote. It failed.\" and left. " + "Then the chamber adjourned for the week after the vote. ".repeat(6);
const pp = summaryParagraphs(planted);
check("planted: text unchanged", collapse(pp.paragraphs.join(" ")) === collapse(planted));
check("planted: no break after U.S.", !pp.paragraphs.some((p) => /U\.S\.$/.test(p)));
check("planted: no break inside the quote", !pp.paragraphs.some((p) => /"The vote\.$/.test(p)));
const protStart = planted.indexOf("Senators debated");
const protEnd = planted.indexOf("Dr. Smith");
const prot = summaryParagraphs(planted, [{ start: protStart, end: protEnd }]);
check("planted: a protected range is never split", prot.offsets.every((o) => o <= protStart || o >= protEnd));

// Card summaries: whole sentences shown, nothing lost.
for (const s of summaries.slice(0, 400)) {
  const [shown, rest] = splitSummaryForCard(s, 170);
  check("card split loses nothing", shown + rest === s.trim(), s.slice(0, 50));
  if (rest) check("card shows whole sentences", /[.!?]["”’)]?$/.test(shown), shown.slice(-30));
}

// ---------------------------------------------------------------------------
// The attributed excerpt (CEO 2026-12-17). A card no model wrote carries ONE
// verbatim sentence from ONE source, and every surface must print it as that
// outlet's words: "From <Outlet>" and the sentence in quotation marks. It is
// rendered here, through the real component and React's server renderer, not
// inferred from source text. Emitted under node_modules so the compiled
// component resolves react from the frontend's own install.
// ---------------------------------------------------------------------------
const excOut = mkdtempSync(join(ROOT, "node_modules", ".void-excerpt-"));
let excerptCards = 0;
try {
  execFileSync("npx", ["tsc", join(ROOT, "app/lib/excerpt.ts"), join(ROOT, "app/components/SourceExcerpt.tsx"),
    "--outDir", excOut, "--module", "commonjs", "--target", "es2022", "--jsx", "react-jsx",
    "--esModuleInterop", "--skipLibCheck", "--rootDir", join(ROOT, "app")], { stdio: "inherit" });
  writeFileSync(join(excOut, "package.json"), '{"type":"commonjs"}');
  const req = createRequire(join(excOut, "index.js"));
  const { excerptView, excerptFieldsFromRow } = req("./lib/excerpt.js");
  const SourceExcerpt = req("./components/SourceExcerpt.js").default;
  const React = req("react");
  const { renderToStaticMarkup } = req("react-dom/server");
  const render = (p) => renderToStaticMarkup(React.createElement(SourceExcerpt, p));

  const SENT = "Floodwaters forced the evacuation of about 40,000 residents from the river district on Tuesday, the governor said.";
  const html = render({ summary: SENT, summaryKind: "excerpt", excerptOutlet: "The Daily Ledger" });
  check("excerpt: the card names the outlet", html.includes("From The Daily Ledger"), html);
  check("excerpt: the sentence is printed verbatim inside quotation marks", html.includes(`\u201C${SENT}\u201D`), html);
  check("excerpt: the label and the sentence carry their classes",
    html.includes('class="source-excerpt__from"') && html.includes('class="source-excerpt__text"'), html);
  // Planted defects: none of these may print a source's sentence.
  check("excerpt planted: no outlet prints nothing", render({ summary: SENT, summaryKind: "excerpt", excerptOutlet: "" }) === "");
  check("excerpt planted: a written card is not an excerpt", render({ summary: SENT }) === "");
  check("excerpt planted: over 30 words prints nothing",
    render({ summary: `${"word ".repeat(31).trim()}.`, summaryKind: "excerpt", excerptOutlet: "AP" }) === "");
  const legacy = excerptFieldsFromRow({ summary_tier: "rule_based", summary: SENT });
  check("excerpt planted: rule-based text with no marking is headline only, never Void's summary",
    legacy.summaryKind === "headline_only" && legacy.summary === "", JSON.stringify(legacy));
  check("excerpt: a written row carries no excerpt fields",
    Object.keys(excerptFieldsFromRow({ summary_tier: "flash", summary: SENT, summary_kind: "excerpt" })).length === 0);

  // Every rule-based card in the committed feed renders with its attribution.
  const feedPath = join(ROOT, "build-data/feed.json");
  const feedRows = existsSync(feedPath) ? (JSON.parse(readFileSync(feedPath, "utf8")).clusters ?? []) : [];
  for (const r of feedRows.filter((x) => x.summary_tier === "rule_based")) {
    const f = excerptFieldsFromRow(r);
    if (f.summaryKind !== "excerpt") continue;
    excerptCards += 1;
    const h = render({ summary: f.summary, summaryKind: f.summaryKind, excerptOutlet: f.excerptOutlet });
    check(`excerpt in the feed: ${String(r.id).slice(0, 8)} names ${f.excerptOutlet}`, h.includes(`From ${f.excerptOutlet}`), h);
  }
  check("excerpt: view and fields agree", !!excerptView({ summary: SENT, summaryKind: "excerpt", excerptOutlet: "AP" }));
} finally {
  rmSync(excOut, { recursive: true, force: true });
}

// Every surface that prints a card's summary routes an excerpt through the
// attribution: the three cards and Paper branch on excerptView, the Deep Dive
// summary takes the marking, and its three shells hand it over.
const src = (f) => readFileSync(join(ROOT, f), "utf8");
for (const f of ["app/components/StoryCard.tsx", "app/components/LeadStory.tsx",
                 "app/components/MobileStoryCard.tsx", "app/components/DeepDiveSummary.tsx",
                 "app/paper/PaperContent.tsx"]) {
  const t = src(f);
  check(`${f} renders SourceExcerpt for an excerpt`, /<SourceExcerpt\b/.test(t) && /excerptView\(/.test(t));
}
for (const f of ["app/components/DeepDive.tsx", "app/components/InlineDeepDive.tsx",
                 "app/components/StandaloneDeepDive.tsx"]) {
  check(`${f} hands the Deep Dive summary its excerpt marking`,
    /summaryKind=\{story\.summaryKind\}/.test(src(f)) && /excerptOutlet=\{story\.excerptOutlet\}/.test(src(f)));
}
// Two card bodies per mobile card; each CardSummary is the written branch.
const msc = src("app/components/MobileStoryCard.tsx");
check("every mobile CardSummary sits behind !excerptView",
  (msc.match(/<CardSummary/g) ?? []).length === (msc.match(/!excerptView\(story\) && <p[^>]*><CardSummary/g) ?? []).length);

rmSync(out, { recursive: true, force: true });
if (failures) {
  console.log(`FAIL  summary paragraphs: ${failures} problem(s) over ${summaries.length} summaries`);
  process.exit(1);
}
console.log(`PASS  summary paragraphs: ${summaries.length} real summaries, text unchanged, ${split} split, no break inside an abbreviation, a quote or a mark`);
console.log(`PASS  attributed excerpt: the card renders "From <Outlet>" and the quoted sentence; ${excerptCards} excerpt card(s) in the committed feed`);
