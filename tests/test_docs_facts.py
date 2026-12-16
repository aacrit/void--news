#!/usr/bin/env python3
"""Self-descriptive numbers in CLAUDE.md must match what is on disk.

Rule 1 says nothing Void publishes may contain a factual error. The document
that states rule 1 broke it twice: it claimed 62 of 78 History scripts were
written and 49 rendered, when both were 78, and its layout block repeated the
62. Nothing regenerates these numbers, so they rot silently.

This is the same defect class as the "50 stories" copy that survived the feed
moving to 20 in September: a count restated in prose, far from the thing it
counts. `frontend/test/copy-facts.test.mjs` gates that class in the frontend.
This gates it in the docs.
"""
import glob
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = ROOT / "CLAUDE.md"

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if not cond:
        failures.append(f"{name}: {detail}" if detail else name)


text = CLAUDE.read_text()

# ---------------------------------------------------------------- real counts
scripts = len(glob.glob(str(ROOT / "data/history/scripts/*.txt")))
events = len(glob.glob(str(ROOT / "data/history/events/*.yaml")))

manifest = ROOT / "frontend/public/data/history-audio.json"
rendered = 0
if manifest.exists():
    rendered = len(json.loads(manifest.read_text()).get("episodes", []))

roster = ROOT / "data/sources.json"
sources = 0
if roster.exists():
    blob = json.loads(roster.read_text())
    entries = blob.get("sources", blob) if isinstance(blob, dict) else blob
    sources = len(entries)

# ------------------------------------------------- "N/78 scripts written" etc.
# The denominator is the event catalogue; the numerator is what exists.
NUMERATORS = {"scripts written": scripts, "rendered": rendered}

for numer, denom, label in re.findall(
    r"(\d+)\s*/\s*(\d+)\s+(scripts written|rendered)", text
):
    check(
        f"CLAUDE.md '{numer}/{denom} {label}'",
        int(numer) == NUMERATORS[label] and int(denom) == events,
        f"disk says {NUMERATORS[label]}/{events}",
    )

# --------------------------------------------------- the layout block's counts
LAYOUT = {
    r"history/events \((\d[\d,]*)\)": ("history/events", events),
    r"history/scripts \((\d[\d,]*)\)": ("history/scripts", scripts),
    r"sources\.json \((\d[\d,]*)\)": ("sources.json", sources),
}
for pattern, (label, actual) in LAYOUT.items():
    for claimed in re.findall(pattern, text):
        check(
            f"CLAUDE.md layout '{label} ({claimed})'",
            int(claimed.replace(",", "")) == actual,
            f"disk says {actual}",
        )

# ------------------------------------------------- the prose event count, once
for claimed in re.findall(r"Live, (\d+) events, static JSON", text):
    check(
        f"CLAUDE.md 'Live, {claimed} events'",
        int(claimed) == events,
        f"disk says {events}",
    )

# --------------------------------------------- the source count in the tagline
for claimed in re.findall(r"\*\*([\d,]+) sources\*\*|^([\d,]+) sources", text, re.M):
    got = claimed[0] or claimed[1]
    check(
        f"CLAUDE.md '{got} sources'",
        int(got.replace(",", "")) == sources,
        f"roster says {sources}",
    )

# ------------------------------- History audio served and the podcast feed size
# CLAUDE.md said "78/78 rendered" and "podcast-history.xml (78)" while the feed
# carried 74: four episodes are `audio_withdrawn` in the manifest, their MP3s
# deleted (live audit 2026-12-16). Rendered and served are different counts,
# so both are stated and both are checked.
served = 0
if manifest.exists():
    _eps = json.loads(manifest.read_text()).get("episodes", {})
    _eps = _eps.values() if isinstance(_eps, dict) else _eps
    served = sum(1 for e in _eps if isinstance(e, dict) and not e.get("audio_withdrawn"))
_feed = ROOT / "frontend/public/podcast-history.xml"
feed_items = _feed.read_text().count("<item>") if _feed.exists() else 0
check("podcast-history.xml carries every served History episode",
      feed_items == served, f"feed {feed_items}, manifest serves {served}")
_served_claims = re.findall(r"(\d+) served\*\*", text)
check("CLAUDE.md states how many History episodes are served", bool(_served_claims))
for claimed in _served_claims:
    check(f"CLAUDE.md '{claimed} served'", int(claimed) == served,
          f"manifest serves {served}")
for claimed in re.findall(r"`podcast-history\.xml` \((\d+)", text):
    check(f"CLAUDE.md 'podcast-history.xml ({claimed})'", int(claimed) == feed_items,
          f"the feed carries {feed_items}")

# ------------------------------------------------ the flash-lite cap, as measured
# CLAUDE.md gave flash-lite "20 requests/DAY". The pipeline audit (2026-12-16)
# counted 16 to 202 lite requests a run with no lite 429: the figure was the
# flash cap copied onto the wrong row. It must not come back.
_lite_row = next((ln for ln in text.splitlines() if ln.startswith("| `gemini-3.5-flash-lite`")), "")
check("CLAUDE.md has a flash-lite budget row", bool(_lite_row))
check("CLAUDE.md does not give flash-lite the flash cap of 20 a day",
      not re.search(r"\b20 requests/DAY", _lite_row), _lite_row[:120])

# ------------------------------------------ the voice bible describes the code
# Rev 1 of VOICE-BRAND.md described six Gemini-TTS hosts on a four-runs-a-day
# schedule for three months after the pipeline went to one Kokoro run a day,
# and used the em dash 59 times while banning it. A production prompt still
# obeyed the retired roster when the 2026-09-21 audit found it.
VOICE = ROOT / "docs/VOICE-BRAND.md"
voice = VOICE.read_text()
DASHES = {"—": "em dash", "–": "en dash"}
for ch, label in DASHES.items():
    n = voice.count(ch)
    check(f"VOICE-BRAND.md carries no {label}", n == 0, f"{n} found")
check("VOICE-BRAND.md names Kokoro", "Kokoro" in voice)
for retired in ("Gemini voice", "4 runs", "runs/day"):
    check(f"VOICE-BRAND.md does not say '{retired}'", retired not in voice)

# ---------------------------------------- the design system describes the code
# Rev 22 of DESIGN-SYSTEM.md was the reference every section built after it
# had, and it was four months stale: it named the product `void --x`,
# documented the edition tabs six revs after they were collapsed, and
# specified BiasLens and BiasInspector after both were deleted. The 2026-09-21
# brand audit traced the three-masthead, four-token-system drift back to it.
# These are the cheap, mechanical halves of that: a name, a retired control,
# a deleted component, and the dash ban the doc itself states.
DESIGN = ROOT / "docs/DESIGN-SYSTEM.md"
design = DESIGN.read_text()
for ch, label in DASHES.items():
    n = design.count(ch)
    check(f"DESIGN-SYSTEM.md carries no {label}", n == 0, f"{n} found")
for retired in ("void --news", "edition tab", "BiasLens", "BiasInspector"):
    check(
        f"DESIGN-SYSTEM.md does not say '{retired}'",
        retired not in design,
        "retired; see the 2026-09-21 brand audit",
    )
# A component the doc specifies must exist on disk.
COMPONENTS = ROOT / "frontend/app/components"
for name in sorted(set(re.findall(r"`(?:components/)?([A-Z][A-Za-z]+)\.tsx`", design))):
    check(
        f"DESIGN-SYSTEM.md names components/{name}.tsx",
        (COMPONENTS / f"{name}.tsx").exists(),
        "no such file",
    )

# ------------------------------------ retired infrastructure stated as current
# A doc that says "Supabase", "Gemini TTS" or "4x daily" in the present tense
# either carries the Historical banner under its title, or is listed here with
# the reason it may keep the words.
BANNER = (
    "> Historical. Written before the 2026-09-01 Supabase decommission and "
    "the Kokoro switch; the current state is CLAUDE.md."
)
STALE_TERMS = re.compile(r"Supabase|Gemini[ -]TTS|4x daily")
# A line that says the thing is gone is not a claim that it is current.
PAST_TENSE = re.compile(r"retired|decommission|historical|\bwas\b|\bwere\b|\bdead\b")
ALLOWED_WITHOUT_BANNER = {
    # Referenced from CLAUDE.md; each names the decommission as past.
    "CHANGELOG.md": "verbatim revision record",
    "OPEN-ITEMS.md": "describes Revolt's dead Supabase fallback as unfinished work",
    "HISTORY-AUDIO.md": "one line, on Revolt's dead fallback",
    "PODCAST-DISTRIBUTION.md": "explains why podcast-us.xml was deleted",
    # Dated reports, read as such by their titles.
    "EDITORIAL-AUDIT-2026-08-10.md": "dated report",
    "FEED-QUALITY-AUDIT-2026-06-28.md": "dated report",
    "INDEPENDENT-REVIEW-2026-06-11.md": "dated report",
    "PERF-REPORT-2026-03-22.md": "dated report",
    # Undated, not in the audit's banner list; candidates for the banner.
}
for path in sorted((ROOT / "docs").glob("*.md")):
    lines = path.read_text().split("\n")
    stale = [l for l in lines if STALE_TERMS.search(l) and not PAST_TENSE.search(l)]
    if not stale:
        continue
    if BANNER in lines[:3] or path.name in ALLOWED_WITHOUT_BANNER:
        continue
    check(
        f"docs/{path.name} states retired infrastructure as current",
        False,
        f"{len(stale)} line(s), first: {stale[0].strip()[:80]!r}; add the "
        "Historical banner under the title or list it in ALLOWED_WITHOUT_BANNER",
    )
for name in ALLOWED_WITHOUT_BANNER:
    check(f"allowlisted docs/{name} exists", (ROOT / "docs" / name).exists())

# ---------------------------------------------------------------------------
# The lean engine's text authority, as CLAUDE.md states it
# ---------------------------------------------------------------------------
# CLAUDE.md described the lean as a weighted blend, "~90/10 text-weighted on a
# full article". It is not a blend at all: it is a baseline plus a deviation
# bounded by delta_max, so a RATED outlet's article can move 10 points and no
# more, whatever it says and however long it is. The stated ratio was wrong in
# structure and inverted in magnitude, and it survived because nothing read the
# constants back. This does.
# READ FROM SOURCE, NOT IMPORTED. `political_lean` pulls in textblob and the
# spaCy chain, which the docs job does not install, so this raised
# ModuleNotFoundError in CI. It went unnoticed for as long as it did because the
# build step ahead of it was failing first and this gate never ran: a gate that
# cannot execute is not a gate, which is the same lesson as the pipeline
# committing a feed nothing had built.
#
# Only three integer constants are needed. Reading them out of the file keeps
# the assertion exact (a changed constant still fails) and costs no dependency.
def _delta_constants() -> dict:
    import ast
    src = (ROOT / "pipeline" / "analyzers" / "political_lean.py").read_text("utf-8")
    want = {"_TEXT_DELTA_MAX", "_CENTER_TEXT_DELTA_MAX", "_STATE_TEXT_DELTA_MAX",
            "_LENGTH_FULL_CONFIDENCE"}
    out = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        else:
            continue
        if (isinstance(target, ast.Name) and target.id in want
                and isinstance(value, ast.Constant)):
            out[target.id] = value.value
    missing = want - set(out)
    if missing:
        # Never pass vacuously: an unreadable constant is a failed check, not a
        # skipped one.
        raise SystemExit(f"could not read {sorted(missing)} out of "
                         f"political_lean.py; this gate asserts CLAUDE.md against "
                         f"them and must not silently succeed")
    return out


_deltas = _delta_constants()

claude_md = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
for label, const in (("rated", _deltas["_TEXT_DELTA_MAX"]),
                     ("unrated", _deltas["_CENTER_TEXT_DELTA_MAX"]),
                     ("state-affiliated", _deltas["_STATE_TEXT_DELTA_MAX"])):
    # The table prints each bound as a reachable score or a plus-minus, so the
    # assertion is that the NUMBER appears in the lean section at all. A change
    # to a constant that nobody carried into the table fails here.
    check(f"CLAUDE.md's lean table carries the {label} delta_max "
          f"({const})",
          str(int(const)) in claude_md,
          f"_TEXT_DELTA_MAX-family constant {const} appears nowhere in CLAUDE.md")

# "90/10" may still APPEAR, because the correction quotes the wrong claim in
# order to refute it. What must not come back is the claim standing alone, so
# the assertion is that the refutation is present whenever the ratio is.
check("CLAUDE.md does not state a blend ratio for the lean engine as fact",
      "90/10" not in claude_md
      or "It is not a weighted blend" in claude_md,
      "the '~90/10 text-weighted' claim is back without its refutation")
check("the length-confidence divisor is stated",
      str(int(_deltas["_LENGTH_FULL_CONFIDENCE"])) in claude_md,
      f"{_deltas['_LENGTH_FULL_CONFIDENCE']} appears nowhere in CLAUDE.md")

# ------------------------------------------- the schedules CLAUDE.md quotes
# Rev 85 (P0-2). Every cron moved off minute 0 and 30, where GitHub's
# scheduler started the 11:00 pipeline 4 to 7.5 hours late. The architecture
# line quotes the pipeline's time, so it must be the cron's time, and no
# workflow may schedule on a shared minute. Regex, not yaml: this gate runs
# with the docs job's dependencies. tests/test_workflow_hygiene.py holds the
# full cron grammar; this is the half that ties the docs to it.
_wf_dir = ROOT / ".github" / "workflows"
_cron_re = re.compile(r"^\s*-\s*cron:\s*['\"]([^'\"]+)['\"]", re.M)
for _wf in sorted(_wf_dir.glob("*.yml")):
    for _c in _cron_re.findall(_wf.read_text()):
        _minute = _c.split()[0]
        check(f"{_wf.name} cron '{_c}' is off minute 0 and 30",
              not any(m.lstrip("0") in ("", "30") or m.startswith("*")
                      for m in _minute.split(",")),
              "minute 0 and 30 start hours late on GitHub's scheduler")
_pipe = _cron_re.findall((_wf_dir / "pipeline.yml").read_text())
_said = re.search(r"GitHub Actions \(daily (\d{2}):(\d{2}) UTC", text)
check("CLAUDE.md states the pipeline's daily time", _said is not None)
if _said and _pipe:
    _m, _h = _pipe[0].split()[:2]
    check(f"CLAUDE.md's 'daily {_said.group(1)}:{_said.group(2)} UTC' is pipeline.yml's cron ({_pipe[0]})",
          (int(_said.group(1)), int(_said.group(2))) == (int(_h), int(_m)))

# ------------------------------------------------- the Games row matches disk
# Games was "301-hidden" from 2026-08-03 to 2026-10-02. The row and the
# redirect file must agree, both ways, and the bank size it quotes must be the
# bank's. A rotation that wraps never runs out, so the count is the runway.
_redirects = (ROOT / "frontend/public/_redirects").read_text()
_games_hidden = bool(re.search(r"^/games/?\*?\s+/\s+30[12]\b", _redirects, re.M))
_games_row = re.search(r"^\| \*\*Games\*\* \| (.+) \|$", claude_md, re.M)
check("CLAUDE.md has a Games section-state row", _games_row is not None)
if _games_row:
    _row = _games_row.group(1)
    check("CLAUDE.md Games row agrees with public/_redirects",
          ("301-hidden" in _row) == _games_hidden,
          f"row says {'hidden' if '301-hidden' in _row else 'live'}, "
          f"_redirects says {'hidden' if _games_hidden else 'live'}")
    _undertow = (ROOT / "frontend/app/games/undertow/data.ts").read_text()
    _bank = len(re.findall(r"^    id: \d+,$", _undertow, re.M))
    for _claimed in re.findall(r"(\d+) UNDERTOW puzzles", _row):
        check(f"CLAUDE.md '{_claimed} UNDERTOW puzzles'", int(_claimed) == _bank,
              f"undertow/data.ts holds {_bank}")

# ------------------------------------------- "N validators" matches the registry
# CLAUDE.md said 18 while standard.VALIDATORS held 21, then 22. Counted from the
# registry source (no import: the module pulls the grounding stack).
_std = (ROOT / "pipeline/editorial/standard.py").read_text()
_reg = _std[_std.index("VALIDATORS: list[Validator] = ["):]
_reg = _reg[:_reg.index("\n]\n")]
_n_validators = len(re.findall(r'^\s*Validator\("', _reg, re.M))
for _claimed in re.findall(r"\((\d+) validators", text):
    check(f"CLAUDE.md '{_claimed} validators'", int(_claimed) == _n_validators,
          f"pipeline/editorial/standard.py VALIDATORS holds {_n_validators}")
check("CLAUDE.md states the validator count", bool(re.search(r"\(\d+ validators", text)))

if failures:
    print(f"FAIL  {len(failures)} docs-facts check(s)")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)

print(
    f"PASS  docs facts: {scripts} scripts, {rendered} rendered, "
    f"{events} events, {sources} sources"
)
