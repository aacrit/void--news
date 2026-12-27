#!/usr/bin/env python3
"""A capped query must not have its length published as an exact count.

`_fetch_week_clusters` ended in a bare `.limit(500)`. Both archived Weekly
issues reported `total_clusters: 500`, hitting the cap exactly, two for two,
and the Colophon printed "Assembled from 2,355 articles in 500 story clusters"
as a fact. The real number was unknown and larger. Its sibling
`_fetch_bias_stats` had been given a `truncated` flag in rev 71; this one was
missed, and nothing noticed for two issues.

There are 75 `.limit(` calls in this pipeline and almost all of them are fine:
a cap on work is not a lie, a cap reported as a total is. So this does not
police caps. It policies the one shape that produced the error: a function that
caps a query AND publishes a length as a count AND has no way to say the number
is a floor.

A function trips this if all three hold:
  1. it contains a `.limit(...)` call with a cap that is not literally 1;
  2. it stores a `len(...)` under a key or name that reads as a total;
  3. it never mentions `truncated`, `capped`, `at_least` or `is_floor`.

The fix is never to delete the count. It is to page the query, or to carry a
flag so the page can say "more than", which `Colophon.tsx` already renders.
"""
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
ROOTS = [ROOT / "pipeline", ROOT / "scripts"]

# "total" or "count" as a whole word. Deliberately not a bare "n": `n_single`
# in source_track_record is a matrix split index, not a published number, and a
# lint that cries wolf gets an allowlist entry instead of a fix.
COUNT_NAME = re.compile(r"(^|_)(total|totals|count|counts)($|_)", re.IGNORECASE)
HONEST = ("truncated", "capped", "at_least", "is_floor", "more_than")

# Sites reviewed and judged not to publish a count. Each needs a reason, so
# that adding one is a decision somebody made rather than a line somebody
# pasted. A file only silences the sites named here, never the whole file.
REVIEWED: dict[str, str] = {
    # module::function -> why its cap cannot reach a published count
    "scripts/snapshot_feed.py::main":
        "`count` is the length of the snapshot this file writes, not the size "
        "of the population it was drawn from. It is exact and stays exact.",
}

failures: list[str] = []


def caps(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "limit" and n.args):
            a = n.args[0]
            if isinstance(a, ast.Constant) and a.value == 1:
                continue
            return True
    return False


def published_counts(node: ast.AST) -> list[str]:
    """Names and dict keys that receive a len() inside this function."""
    out = []
    for n in ast.walk(node):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "len"):
            continue
        for parent in ast.walk(node):
            # len() as a dict value: {"total_clusters": len(rows)}
            if isinstance(parent, ast.Dict):
                for k, v in zip(parent.keys, parent.values):
                    if v is n and isinstance(k, ast.Constant) and \
                            isinstance(k.value, str) and COUNT_NAME.search(k.value):
                        out.append(k.value)
            # len() assigned to a name: total_clusters = len(rows)
            if isinstance(parent, ast.Assign) and parent.value is n:
                for t in parent.targets:
                    if isinstance(t, ast.Name) and COUNT_NAME.search(t.id):
                        out.append(t.id)
                    if isinstance(t, ast.Subscript) and \
                            isinstance(t.slice, ast.Constant) and \
                            isinstance(t.slice.value, str) and \
                            COUNT_NAME.search(t.slice.value):
                        out.append(t.slice.value)
    return sorted(set(out))


checked = 0
for root in ROOTS:
    for path in sorted(root.rglob("*.py")):
        if "test_" in path.name:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            failures.append(f"{path.relative_to(ROOT)}: does not parse: {exc}")
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not caps(fn):
                continue
            checked += 1
            names = published_counts(fn)
            if not names:
                continue
            body = ast.get_source_segment(path.read_text(encoding="utf-8"), fn) or ""
            if any(h in body for h in HONEST):
                continue
            key = f"{path.relative_to(ROOT)}::{fn.name}"
            if key in REVIEWED:
                continue
            failures.append(
                f"{key} caps a query and publishes {', '.join(names)} "
                f"as an exact count, with no truncation flag"
            )

if failures:
    print(f"FAIL  {len(failures)} capped-count site(s)")
    for f in failures:
        print(f"  - {f}")
    print("\n  Fix: page the query, or carry a `truncated` flag through to the "
          "page so it can say 'more than'. Do not delete the count.")
    print("  If the cap genuinely cannot reach a published number, add the site "
          "to REVIEWED with a reason.")
    sys.exit(1)

# A lint nobody has watched fail is not a lint. Plant the exact shape the
# Weekly shipped and assert this file would have rejected it.
PLANTED = '''
def _fetch_week_clusters(sb, start, end):
    rows = (sb.table("story_clusters").select("*")
            .gte("first_seen", start).lte("first_seen", end)
            .order("headline_rank", desc=True).limit(500).execute()).data or []
    return {"clusters": rows, "total_clusters": len(rows)}
'''
planted = ast.parse(PLANTED)
fn = next(n for n in ast.walk(planted) if isinstance(n, ast.FunctionDef))
if not (caps(fn) and published_counts(fn) == ["total_clusters"]):
    print("FAIL  the lint no longer catches the defect it was written for")
    sys.exit(1)

# And the fixed shape must pass, or the lint would just ban counting.
FIXED = PLANTED.replace(
    'return {"clusters": rows, "total_clusters": len(rows)}',
    'return {"clusters": rows, "total_clusters": len(rows), "truncated": len(rows) >= 500}')
fixed_fn = next(n for n in ast.walk(ast.parse(FIXED)) if isinstance(n, ast.FunctionDef))
if "truncated" not in (ast.get_source_segment(FIXED, fixed_fn) or ""):
    print("FAIL  the lint does not recognise the fix")
    sys.exit(1)

print("PASS  the lint still catches the Weekly's capped-count shape")
print(f"PASS  {checked} capped quer(ies): none publishes its cap as a count")

# ── The archive's member cap on the shared Deep Dive (UX audits 2026-12-20,
# 12-24, F2). print_archive.py keeps at most 60 members per row, and
# StandaloneDeepDive printed the capped list's length as the story's source
# count: a shared link said "60 sources" under a card that said 68, on 169
# archive pages, and its Bench was counted from the 60. The page must print the
# stored `source_count`, say "N of M shown" wherever its list is shorter, and
# say what its Bench was drawn from. Checked in the source always, and against
# the served HTML when a static export is present (frontend/out).
import html as _html  # noqa: E402
import json as _json  # noqa: E402

DD = ROOT / "frontend" / "app" / "components" / "StandaloneDeepDive.tsx"
dd_src = DD.read_text(encoding="utf-8")
m = re.search(r"const sourceCount = ([^;]+);", dd_src)
if not m or not m.group(1).strip().startswith("story.source.count"):
    print(f"FAIL  StandaloneDeepDive prints {m.group(1) if m else '(no sourceCount)'} as the "
          "story's source count; it must print the stored story.source.count")
    sys.exit(1)
if "total={sourceCount}" not in dd_src:
    print("FAIL  StandaloneDeepDive does not hand the stored count to CoverageList, "
          "so a capped list cannot say 'N of M shown'")
    sys.exit(1)
print("PASS  the shared Deep Dive prints the stored source count, not its capped list's length")

# ── The member cap is ONE named constant (CEO 2026-12-25: 60 -> 120). It was a
# bare `member_cap: int = 60` default, and four frontend comments repeated
# "60" as a fact. The cap is still a cap: `member_count` keeps the whole count,
# so a list cut at it says "N of M shown" (the served check below). A row
# printed under the old cap is widened only on proof (archive/widen.py), and
# the proof must refuse a lookalike.
sys.path.insert(0, str(ROOT / "pipeline"))
from archive import print_archive as _pa  # noqa: E402
from archive import widen as _wd  # noqa: E402

PA_SRC = (ROOT / "pipeline" / "archive" / "print_archive.py").read_text(encoding="utf-8")
if _pa.MEMBER_CAP != 120 or "member_cap: int = MEMBER_CAP" not in PA_SRC \
        or re.search(r"member_cap\s*:\s*int\s*=\s*\d", PA_SRC):
    print(f"FAIL  print_archive's member cap is not the one constant MEMBER_CAP = 120 "
          f"(MEMBER_CAP={_pa.MEMBER_CAP})")
    sys.exit(1)
_stale = [str(p.relative_to(ROOT)) for p in (ROOT / "frontend" / "app").rglob("*.ts*")
          if re.search(r"(keeps|carries) (at most )?(the )?60 members", p.read_text(encoding="utf-8"))]
if _stale:
    print(f"FAIL  frontend copy still states the old 60-member cap as a fact: {_stale}")
    sys.exit(1)
_big = [{"source_id": f"s{i}", "tier": "independent"} for i in range(130)]
if len(_pa._cap_members(_big, _pa.MEMBER_CAP)) != 120:
    print("FAIL  _cap_members does not cap at MEMBER_CAP")
    sys.exit(1)


def _dd(i, sid=None):
    return {"article": {"id": f"a{i:03d}", "url": f"https://x.test/{i}", "published_at": "2026-12-01",
                        "source": {"name": f"Outlet {i}", "tier": "independent", "url": "https://x.test"},
                        "bias_scores": [{"political_lean": 50, "factual_rigor": 60, "confidence": 0.5}]}}


def _member(e):
    return _wd.member_from_deepdive(e, "id-" + e["article"]["source"]["name"], False)


_full = [_dd(i) for i in range(75)]
_row = {"members": _pa._cap_members([_member(e) for e in _full], 60), "member_count": 75, "source_count": 75}
_res = lambda a, k: k.get("source_id") or "id-" + a["source"]["name"]  # noqa: E731
_ok, _why = _wd.widen_row(_row, _full, _res, {})
_planted = {
    "a Deep Dive with one article fewer than member_count": _full[:-1],
    "a Deep Dive missing an archived member": _full[1:] + [_dd(99)],
    "an archived member whose score the Deep Dive does not carry":
        [dict(e, article=dict(e["article"], bias_scores=[{"political_lean": 20}])) if i == 0 else e
         for i, e in enumerate(_full)],
}
_wrong = [k for k, dd in _planted.items() if _wd.widen_row(_row, dd, _res, {})[0] is not None]
_count = dict(_row, source_count=74)
if _ok is None or len(_ok) != 75 or _wrong or _wd.widen_row(_count, _full, _res, {})[0] is not None:
    print(f"FAIL  the widening proof: accepts the real list={_ok is not None} ({_why}); "
          f"accepts a lookalike: {_wrong}")
    sys.exit(1)
print("PASS  the member cap is MEMBER_CAP (120), and a pre-cap row widens only on proof")


def served_count_failures(page: str, source_count: int, listed: int) -> list[str]:
    """What a served /story/<id>/ page gets wrong about its own count."""
    out = []
    flat = re.sub(r"<!-- -->", "", page)  # React's text-node separators
    meta = re.search(r'class="dd-meta-sources[^"]*">([^<]*)<', flat)
    meta_text = _html.unescape(meta.group(1)).strip() if meta else ""
    want = f"{source_count} {'source' if source_count == 1 else 'sources'}"
    if not meta:
        out.append("no source count in the meta line")
    elif meta_text != want:
        out.append(f"meta prints {meta_text!r}, the story has {want!r}")
    cov = re.search(r'class="coverage__count">([^<]*)<', flat)
    cov_text = _html.unescape(cov.group(1)).strip() if cov else ""
    if cov and listed < source_count and cov_text != f"{listed} of {source_count} shown":
        out.append(f"list of {listed} is headed {cov_text!r}, not '{listed} of {source_count} shown'")
    bench = re.search(r'class="bench__count">(.*?)</p>', flat, re.S)
    if bench and listed < source_count:
        said = _html.unescape(re.sub(r"<[^>]+>", "", bench.group(1)))
        if f"{listed} of {source_count} sources listed here" not in said:
            out.append(f"Bench does not say it was drawn from {listed} of {source_count}: {said.strip()!r}")
    return out


# Planted, so the served check is watched failing.
_old = ('<span class="dd-meta-sources text-data">60<!-- --> <!-- -->sources</span>'
        '<span class="coverage__count">60<!-- --> <!-- -->sources</span>')
_new = ('<span class="dd-meta-sources text-data">68<!-- --> <!-- -->sources</span>'
        '<span class="coverage__count">60 of 68 shown</span>')
if len(served_count_failures(_old, 68, 60)) != 2 or served_count_failures(_new, 68, 60):
    print("FAIL  the served-count check no longer tells the old page from the fixed one")
    sys.exit(1)

OUT = ROOT / "frontend" / "out" / "story"
BUILD_DATA = ROOT / "frontend" / "build-data"
from utils.archive_store import archive_present, load_archive  # noqa: E402
if OUT.is_dir() and archive_present(BUILD_DATA):
    rows = load_archive(BUILD_DATA)
    bad, seen, short = [], 0, 0
    for row in rows:
        page_path = OUT / row["id"] / "index.html"
        if not page_path.exists():
            continue
        names = {(mm.get("source_name") or "").strip().lower() for mm in row.get("members") or []}
        names.discard("")
        listed = len(names)
        fewer = listed < (row.get("source_count") or 0)
        # Every capped page, and every twentieth of the rest.
        if not fewer and seen % 20:
            seen += 1
            continue
        seen += 1
        short += fewer
        errs = served_count_failures(page_path.read_text(encoding="utf-8"), row["source_count"], listed)
        if errs:
            bad.append(f"/story/{row['id'][:8]}: " + "; ".join(errs))
    if bad:
        print(f"FAIL  {len(bad)} served Deep Dive(s) print a count the story does not have")
        for b in bad[:8]:
            print(f"  - {b}")
        sys.exit(1)
    print(f"PASS  served Deep Dives: {short} list fewer outlets than the story and say so; "
          "every page checked prints the stored count")
else:
    print("SKIP  served Deep Dives: no frontend/out (run next build to check the served pages)")
