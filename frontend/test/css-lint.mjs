// The CSS lint gate: stylelint with the three rules in .stylelintrc.json and
// nothing else. Runs every stylesheet under app/ and fails on any problem,
// including a stylelint-disable comment that no longer disables anything.
//
//   1. No raw cubic-bezier() outside tokens.css: a curve is a named --ease-* token.
//   2. font-family names one of the four semantic tokens (or Paper's --np-font-*
//      aliases of them, or inherit).
//   3. border-radius is 0, 50%, inherit or a var(). A literal radius that predates
//      the scale carries a disable comment on the line above it, so the list of
//      exceptions is visible in place and can only shrink.
//
//   4. var(--x) with no fallback names a custom property defined somewhere: in a
//      stylesheet under app/, or set from code (a "--x" string in app/, which is
//      how inline styles and setProperty write one). An undefined one makes the
//      declaration invalid at computed-value time, so it silently resets: the
//      Bench's focus ring was var(--focus-ring), defined nowhere, and drew no
//      ring at all for months (UX audits 2026-12-20 and 12-24, F3).
//
// games.css and revolt.css (hidden routes) are exempt from all four, as they are
// from the class parity gate. Run alone: node test/css-lint.mjs
import stylelint from 'stylelint';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFileSync, readdirSync, statSync } from 'node:fs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const result = await stylelint.lint({
  files: ['app/**/*.css'],
  cwd: root,
  formatter: 'string',
  reportNeedlessDisables: true,
});

let problems = 0;
for (const r of result.results) {
  problems += r.warnings.length;
  for (const d of r.deprecations) console.error(`deprecation in ${r.source}: ${d.text}`);
  for (const e of r.invalidOptionWarnings) { problems++; console.error(`invalid option in ${r.source}: ${e.text}`); }
}
if (result.report) process.stdout.write(result.report);

// 4. Undefined custom properties.
const EXEMPT = new Set(['games.css', 'revolt.css']);
const walk = (d) => readdirSync(d).flatMap((f) => {
  const p = path.join(d, f);
  if (f === 'node_modules' || f === '.next') return [];
  return statSync(p).isDirectory() ? walk(p) : [p];
});
const appFiles = walk(path.join(root, 'app'));
const sheets = appFiles.filter((p) => p.endsWith('.css'));
const defined = new Set();
for (const p of sheets) for (const m of readFileSync(p, 'utf8').matchAll(/(--[\w-]+)\s*:/g)) defined.add(m[1]);
for (const p of appFiles.filter((f) => /\.(tsx?|mjs|js)$/.test(f))) {
  for (const m of readFileSync(p, 'utf8').matchAll(/["'`](--[\w-]+)["'`$]/g)) defined.add(m[1]);
}
/** var() references with no fallback whose property `known` does not hold. */
export function undefinedVars(css, known) {
  const t = css.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, ' '));
  return [...t.matchAll(/var\(\s*(--[\w-]+)\s*\)/g)]
    .filter((m) => !known.has(m[1]))
    .map((m) => ({ name: m[1], line: t.slice(0, m.index).split('\n').length }));
}
const planted = undefinedVars('.a { outline: 2px solid var(--focus-ring); color: var(--x, red); }', new Set(['--accent-warm']));
if (planted.length !== 1 || planted[0].name !== '--focus-ring') {
  problems++;
  console.error('css-lint: the undefined-var check no longer catches var(--focus-ring)');
}
for (const p of sheets) {
  if (EXEMPT.has(path.basename(p))) continue;
  for (const u of undefinedVars(readFileSync(p, 'utf8'), defined)) {
    problems++;
    console.error(`${path.relative(root, p)}:${u.line} var(${u.name}) is defined nowhere, so the declaration resets`);
  }
}
const files = result.results.length;
if (problems) {
  console.error(`css-lint: ${problems} problem(s) across ${files} stylesheets`);
  process.exit(1);
}
console.log(`css-lint: ${files} stylesheets, no raw curve, no stray font, no literal radius without a disable, no undefined var()`);
