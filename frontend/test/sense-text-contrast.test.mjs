/**
 * No sensationalism, rigor or type-ramp colour may be used as TEXT below AA.
 *
 * --sense-high (#EF4444) is 3.16:1 on the light paper (#F0EBDD); --sense-medium
 * (#EAB308) is worse. They are NON-text stops (dots, bars, underlines), where
 * 3:1 is the bar. The "Contested" tag used --sense-high as text until
 * 2026-12-09 (it was fixed once, for the Bench word, on 2026-09-21, and this
 * one stayed). This test reads every `color:` declaration (CSS, and style
 * objects in TS/TSX) and every `color=` JSX prop that resolves to one of those
 * tokens, and fails any under 4.5:1 on either paper. Non-text properties
 * (background, border, box-shadow, fill, stroke, custom properties) are not
 * read. A `color=` prop that is not text goes in NON_TEXT_PROPS with a reason.
 *
 * Run: node test/sense-text-contrast.test.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve, relative } from "node:path";

const ROOT = resolve(import.meta.dirname, "..");
const APP = join(ROOT, "app");
const PAPERS = { light: "#F0EBDD", dark: "#1C1A17" };
const MIN = 4.5;

// file:token -> why it is not text
const NON_TEXT_PROPS = new Set([
  "app/components/Sigil.tsx:--sense-high", // InkUnderline stroke
  "app/components/Sigil.tsx:--sense-low", // InkUnderline stroke
]);

export function lum(hex) {
  const h = hex.replace("#", "");
  const c = [0, 2, 4].map((i) => {
    const v = parseInt(h.slice(i, i + 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
export function contrast(a, b) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

function walk(dir, acc = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) walk(p, acc);
    else if (/\.(css|ts|tsx)$/.test(n)) acc.push(p);
  }
  return acc;
}

export function tokenValues(tokensCss) {
  const vals = {};
  for (const m of tokensCss.matchAll(/(--(?:sense|rigor|type)-[a-z]+)\s*:\s*(#[0-9a-fA-F]{6})/g)) vals[m[1]] = m[2];
  return vals;
}

/** Every text-colour use of a watched token in one file's source. */
export function textUses(src, isCss) {
  const found = [];
  const re = isCss
    ? /(?:^|[;{\s])color\s*:\s*([^;}]+)/g
    : /(?:\bcolor\s*:\s*|\bcolor=\{?)\s*["'`]?([^,;}\n]*var\(--(?:sense|rigor|type)-[^)]*\)[^,;}\n]*)/g;
  for (const m of src.matchAll(re)) {
    for (const t of m[1].matchAll(/var\((--(?:sense|rigor|type)-[a-z]+)/g)) found.push(t[1]);
  }
  return found;
}

export function problems(files, vals) {
  const out = [];
  for (const [rel, src] of files) {
    for (const tok of textUses(src, rel.endsWith(".css"))) {
      if (NON_TEXT_PROPS.has(`${rel}:${tok}`)) continue;
      const hex = vals[tok];
      if (!hex) { out.push(`${rel}: ${tok} has no value in tokens.css`); continue; }
      for (const [mode, paper] of Object.entries(PAPERS)) {
        const r = contrast(hex, paper);
        if (r < MIN) out.push(`${rel}: ${tok} (${hex}) used as text is ${r.toFixed(2)}:1 on the ${mode} paper ${paper}, under ${MIN}`);
      }
    }
  }
  return out;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const vals = tokenValues(readFileSync(join(APP, "styles", "tokens.css"), "utf8"));
  let failures = 0;
  const ok = (cond, msg) => { if (!cond) { failures++; console.error("FAIL " + msg); } };

  // The tokens are what the design doc says they are.
  ok(Math.abs(contrast(vals["--sense-high"], PAPERS.light) - 3.16) < 0.02, "--sense-high light contrast is no longer ~3.16; update this test");

  // Planted defects: the original defect and the yellow, in CSS and in TSX.
  const planted = [
    ["planted.css", ".x .y { color: var(--sense-high); }"],
    ["planted2.css", ".x { color: var(--sense-medium) }"],
    ["planted.tsx", `const s = { color: "var(--rigor-medium)" };`],
  ];
  ok(problems(planted, vals).length === 3, "planted defects were not all caught: " + JSON.stringify(problems(planted, vals)));
  // Non-text uses are not read.
  const fine = [["f.css", ".a { background: var(--sense-high); border-top-color: var(--rigor-low); box-shadow: 0 0 0 1px var(--sense-high); --point-mark: var(--sense-high); }"]];
  ok(problems(fine, vals).length === 0, "a non-text use was flagged");

  const files = walk(APP).map((p) => [relative(ROOT, p), readFileSync(p, "utf8")]);
  for (const p of problems(files, vals)) ok(false, p);

  if (failures) { console.error(`\n${failures} failure(s)`); process.exit(1); }
  console.log(`ok: ${files.length} files, no sensationalism/rigor/type token is text under ${MIN}:1`);
}
