#!/usr/bin/env python3
"""The daily phrase-count path stays bounded, and bounded by the right rules.

`phrase_counts.record_daily` runs every day inside the pipeline (step 9e). The
harvest entry point it replaced would have kept every phrase from a daily run,
because a day's one to five articles per outlet never reaches the band's
denominator: replayed at the measured direct-feed volume that was 765,142 rows
after one day and 18.3M after thirty. So the gate asserts the three rules that
bound it and the alarm behind them, each against a planted case:

  - a headline is not an article (short bodies are skipped, not counted)
  - only phrases the derivation can score are stored
  - a phrase seen once today is kept (it may be seen again tomorrow), which is
    exactly what the harvest band would have thrown away
  - a phrase that never spread is pruned by age; one still in use never is
  - past the ceiling nothing is recorded, and nothing is pruned to fit
  - the table still holds no article identifier and no row over three words

Runs with no network, no state DB and no VOID_SQLITE_PATH.
"""
from __future__ import annotations

import importlib.util
import os
import json
import pathlib
import sqlite3
import sys

# Sections 1-8 test recording, so the pause flag is cleared for them whatever
# the environment says; section 9 sets it.
_PAUSE_ENV_AT_START = os.environ.pop("PHRASE_RECORDING_PAUSED", None)

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))


def load(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "pipeline" / "analyzers" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pc = load("phrase_counts")
# The committed decision file (data/phrase_recording.json) pauses the live run;
# sections 1-8 test recording, so they read a file that does not exist.
_REAL_PAUSE_FILE = pc.PAUSE_FILE
pc.PAUSE_FILE = ROOT / "tests" / "_no_such_phrase_pause_file.json"
ld = load("lexicon_derive")

failures: list[str] = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(name)


FILLER = ("Officials met on Tuesday to review the proposal and discuss funding for "
          "regional transport projects across several districts. ") * 12
BODY = FILLER + " the wealth tax debate continued in parliament. "
assert len(BODY.split()) >= pc.DAILY_MIN_BODY_WORDS


def fresh():
    conn = sqlite3.connect(":memory:")
    return conn


# Sections 1-6 test the rules behind the gate, so the gate is opened for them
# (admit on first sighting). Section 8 tests the gate itself at its real setting.
REAL_GATE = pc.GATE_SIGHTINGS
pc.GATE_SIGHTINGS = 1


def phrases_for(conn, sid):
    return {p: c for p, c in conn.execute(
        "select phrase, count from outlet_phrase_counts where source_id=?", (sid,))}


# --- 1. A headline is not an article ---------------------------------------
conn = fresh()
rep = pc.record_daily(conn, [
    {"source_id": "a", "full_text": "Wealth tax debate continues"},     # headline only
    {"source_id": "a", "full_text": BODY},
], "2026-09-01T11:00:00Z")
arts = dict(conn.execute("select source_id, articles from outlet_phrase_articles"))
check("a headline-only row is skipped, not counted", rep["skipped_short"] == 1, str(rep))
check("the denominator counts only full bodies", arts.get("a") == 1, str(arts))

# --- 2. Only phrases the derivation can score -------------------------------
stored = set(phrases_for(conn, "a"))
emittable = set(ld.phrases(BODY))
check("every stored phrase is one lexicon_derive.phrases() can emit",
      stored <= emittable, str(sorted(stored - emittable)[:5]))
check("stop-bracketed furniture is not stored", "of the" not in stored and "in the" not in stored)
check("a stop unigram is not stored", "the" not in stored)
check("the planted phrase is stored", "wealth tax" in stored)

# --- 3. A phrase seen once today survives, and the cap is fixed by URL -------
conn = fresh()
pc.record_daily(conn, [{"source_id": "o", "url": "u0", "full_text": FILLER + " rare phrase sighting here"}],
                "2026-09-01T11:00:00Z")
check("a once-today phrase is kept for tomorrow",
      phrases_for(conn, "o").get("rare phrase sighting") == 1)
pc.record_daily(conn, [{"source_id": "o", "url": "u1", "full_text": FILLER + " rare phrase sighting again"}],
                "2026-09-02T11:00:00Z")
check("and it accumulates across days",
      phrases_for(conn, "o").get("rare phrase sighting") == 2)

import hashlib  # noqa: E402
import random  # noqa: E402
busy = [{"source_id": "busy", "url": f"https://x.example/{i}",
         "full_text": FILLER + f" marker{chr(97 + i)} words"} for i in range(25)]
kept_urls = sorted(busy, key=lambda r: hashlib.sha1(r["url"].encode()).hexdigest())[:pc.DAILY_PER_OUTLET_CAP]
expect = {f"marker{r['full_text'].split('marker')[1][0]}" for r in kept_urls}


def run_cap(rows):
    c = fresh()
    rep = pc.record_daily(c, rows, "2026-09-01T11:00:00Z")
    got = {p for p in phrases_for(c, "busy") if p.startswith("marker") and " " not in p}
    arts = dict(c.execute("select source_id, articles from outlet_phrase_articles"))
    return rep, got, arts


rep, got, arts = run_cap(busy)
check("a busy outlet is capped at DAILY_PER_OUTLET_CAP bodies a day",
      arts.get("busy") == pc.DAILY_PER_OUTLET_CAP and rep["capped"] == 25 - pc.DAILY_PER_OUTLET_CAP,
      f"{arts} {rep['capped']}")
check("the kept bodies are the lowest URL hashes, not the first in the feed",
      got == expect, f"{sorted(got)} vs {sorted(expect)}")
shuffled = busy[:]
random.Random(7).shuffle(shuffled)
check("feed order does not change which bodies are kept", run_cap(shuffled)[1] == expect)

# --- 4. Retention by spread and age -----------------------------------------
conn = fresh()
day0 = "2026-09-01T11:00:00Z"
pc.record_daily(conn, [{"source_id": "solo", "full_text": FILLER + " sacramento county ordinance"}], day0)
for sid in ("x1", "x2", "x3"):
    pc.record_daily(conn, [{"source_id": sid, "full_text": FILLER + " border funding vote"}], day0)
# 11 days later (past the early window, inside the late one), nothing new
# mentions either phrase.
pc.record_daily(conn, [], "2026-09-12T11:00:00Z")
solo = phrases_for(conn, "solo")
check("a phrase at one outlet is pruned after the early window",
      "sacramento county ordinance" not in solo, str(sorted(solo)[:5]))
check("a phrase at three outlets survives the early window",
      "border funding vote" in phrases_for(conn, "x1"))
# Still used by one outlet on day 15: its newest row is fresh, so it is not old.
conn2 = fresh()
pc.record_daily(conn2, [{"source_id": "solo", "full_text": FILLER + " harbour dredging levy"}], day0)
pc.record_daily(conn2, [{"source_id": "solo", "full_text": FILLER + " harbour dredging levy"}],
                "2026-09-15T11:00:00Z")
pc.record_daily(conn2, [], "2026-09-16T11:00:00Z")
check("a phrase still in use is never aged out",
      "harbour dredging levy" in phrases_for(conn2, "solo"))
# 57 days on, three outlets is not enough.
pc.record_daily(conn, [], "2026-10-28T11:00:00Z")
check("a phrase that never reached RETAIN_MIN_OUTLETS_LATE outlets is pruned after the late window",
      "border funding vote" not in phrases_for(conn, "x1"))

# --- 4b. The late rule is the derivation's own floor (rev 85, P2-3) ---------
check("the late rule keeps only what the derivation can score (MIN_OUTLETS)",
      pc.RETAIN_MIN_OUTLETS_LATE == ld.MIN_OUTLETS, f"{pc.RETAIN_MIN_OUTLETS_LATE} vs {ld.MIN_OUTLETS}")
check("the late window is two gate generations",
      pc.RETAIN_LATE_DAYS == 2 * pc.GATE_GEN_DAYS)
conn = fresh()
for k in range(12):                                   # 8 or more: kept forever before rev 85
    pc.record_daily(conn, [{"source_id": f"m{k}", "full_text": FILLER + " estuary toll bridge"}], day0)
for k in range(pc.RETAIN_MIN_OUTLETS_LATE):
    pc.record_daily(conn, [{"source_id": f"w{k}", "full_text": FILLER + " pension triple lock"}], day0)
pc.record_daily(conn, [], "2026-09-16T11:00:00Z")    # 15 days dormant
check("a dormant phrase at 12 outlets is pruned after the late window",
      "estuary toll bridge" not in phrases_for(conn, "m0"))
check("a dormant phrase at MIN_OUTLETS outlets is kept",
      "pension triple lock" in phrases_for(conn, "w0"))

# --- 4c. Days to the ceiling, from the last run's counters ------------------
conn = fresh()
r1 = pc.record_daily(conn, [{"source_id": "a", "full_text": BODY}], day0)
check("a run records its counters", conn.execute("select count(*) from pc_run").fetchone()[0] == 1)
check("and reports its net gain and days to the ceiling",
      r1["daily_gain"] == r1["rows_after"] - r1["rows_before"] > 0
      and r1["days_to_ceiling"] is not None,
      str({k: r1.get(k) for k in ("daily_gain", "days_to_ceiling")}))
# Fixtures are placed relative to the ceiling, so raising it on a measurement
# does not rewrite them.
far, near = pc.DAILY_MAX_ROWS - 5_550_000, pc.DAILY_MAX_ROWS - 5_000_000
conn.execute("insert into pc_run values ('2026-10-02T11:00:00Z', ?, ?, 400000, 30000, 850)",
             (far - 370000, far))
proj = pc.projection(conn)
check("+370k a day with 5.55M of room is about 15 days to the ceiling, no warning",
      proj["days_to_ceiling"] == round(5_550_000 / 370000, 1)
      and not proj["projection_warn"], str(proj))
conn.execute("insert into pc_run values ('2026-10-03T11:00:00Z', ?, ?, 700000, 70000, 850)",
             (near - 630000, near))
check("+630k a day with 5M of room is under 14 days and warns", pc.projection(conn)["projection_warn"])
conn.execute("insert into pc_run values ('2026-10-04T11:00:00Z', ?, ?, 100000, 200000, 850)",
             (near, near - 100000))
proj = pc.projection(conn)
check("a shrinking table projects no ceiling and does not warn",
      proj["days_to_ceiling"] is None and not proj["projection_warn"], str(proj))
check("the warning threshold is two weeks", pc.PROJECTION_WARN_DAYS == 14)
_main_src = (ROOT / "pipeline" / "main.py").read_text(encoding="utf-8")
check("main.py prints the projection and records it for engine.json",
      'rep.get("days_to_ceiling")' in _main_src and '"phrase_counts": _phrase_report' in _main_src)

# --- 5. The ceiling halts, it does not prune to fit -------------------------
conn = fresh()
pc.record_daily(conn, [{"source_id": "a", "full_text": BODY}], day0)
before = conn.execute("select count(*) from outlet_phrase_counts").fetchone()[0]
saved = pc.DAILY_MAX_ROWS
pc.DAILY_MAX_ROWS = before - 1
try:
    rep = pc.record_daily(conn, [{"source_id": "b", "full_text": BODY}], "2026-09-02T11:00:00Z")
finally:
    pc.DAILY_MAX_ROWS = saved
after = conn.execute("select count(*) from outlet_phrase_counts").fetchone()[0]
check("past the ceiling the run records nothing", rep["halted"] and not phrases_for(conn, "b"))
check("and prunes nothing to fit", after == before, f"{before} -> {after}")

# A halted table still runs its ordinary retention rules, so it can come back
# under the ceiling by itself (it could not: run #412 halted from 10-23 on).
conn = fresh()
pc.record_daily(conn, [{"source_id": "a", "full_text": BODY}], day0)
before = conn.execute("select count(*) from outlet_phrase_counts").fetchone()[0]
pc.DAILY_MAX_ROWS = before - 1
try:
    rep = pc.record_daily(conn, [{"source_id": "b", "full_text": BODY}], "2026-10-15T11:00:00Z")
finally:
    pc.DAILY_MAX_ROWS = saved
check("past the ceiling, retention still runs and a table it clears records again",
      rep["pruned"] > 0 and not rep["halted"], str({k: rep.get(k) for k in ("pruned", "halted")}))

# --- 6. The IP invariant holds on the daily path ----------------------------
conn = fresh()
pc.record_daily(conn, [{"source_id": "a", "full_text": BODY + " " + BODY}], day0)
widest = conn.execute("select max(words) from outlet_phrase_counts").fetchone()[0]
check("no stored phrase exceeds the width bound", widest <= pc.MAX_PHRASE_WORDS, str(widest))
cols = {r[1] for r in conn.execute("pragma table_info(outlet_phrase_counts)")}
check("the table stores no article identifier",
      not (cols & {"article_id", "url", "text", "body", "full_text"}), str(sorted(cols)))

# --- 8. The admission gate ------------------------------------------------
pc.GATE_SIGHTINGS = REAL_GATE
check("the gate is on at three sightings in production", REAL_GATE == 3)
conn = fresh()
art = FILLER + " levy on harbour dredging"
rep1 = pc.record_daily(conn, [{"source_id": "g1", "full_text": art}], "2026-09-01T11:00:00Z")
pc.record_daily(conn, [{"source_id": "g2", "full_text": art}], "2026-09-02T11:00:00Z")
check("a phrase seen twice holds no row", not any(
    "harbour dredging" in p for p in list(phrases_for(conn, "g1")) + list(phrases_for(conn, "g2"))))
rep = pc.record_daily(conn, [{"source_id": "g3", "full_text": art}], "2026-09-03T11:00:00Z")
check("its third sighting is admitted and counted once",
      phrases_for(conn, "g3").get("harbour dredging") == 1, str(rep))
check("gated sightings are reported, not silent",
      rep1["gated"] > 0 and rep1["written"] == 0, str(rep1))
pc.record_daily(conn, [{"source_id": "g1", "full_text": art}], "2026-09-04T11:00:00Z")
check("once a phrase holds a row, every later sighting counts",
      phrases_for(conn, "g1").get("harbour dredging") == 1)
cols = {r[1] for r in conn.execute("pragma table_info(phrase_gate)")}
check("the gate stores bit arrays, never phrase text",
      cols == {"name", "started_at", "bits", "hashes", "array"}, str(sorted(cols)))

# Generations: remembered across one rotation, forgotten after two.
conn = fresh()
once = FILLER + " quarry permit dispute"
pc.record_daily(conn, [{"source_id": "r1", "full_text": once}], "2026-09-01T11:00:00Z")
pc.record_daily(conn, [{"source_id": "r2", "full_text": once}], "2026-09-16T11:00:00Z")  # rotated
pc.record_daily(conn, [{"source_id": "r3", "full_text": once}], "2026-09-17T11:00:00Z")
check("a first sighting survives one rotation (window is one to two generations)",
      phrases_for(conn, "r3").get("quarry permit dispute") == 1)
conn = fresh()
pc.record_daily(conn, [{"source_id": "r1", "full_text": once}], "2026-09-01T11:00:00Z")
pc.record_daily(conn, [{"source_id": "r2", "full_text": once}], "2026-09-16T11:00:00Z")
pc.record_daily(conn, [], "2026-10-01T11:00:00Z")                       # second rotation
pc.record_daily(conn, [{"source_id": "r3", "full_text": once}], "2026-10-16T11:00:00Z")
check("sightings older than two generations are forgotten",
      "quarry permit dispute" not in phrases_for(conn, "r3"))

# --- 9. PHRASE_RECORDING_PAUSED: default off, and a pause is not a halt ------
# Prepared 2026-12-16 with the table 17,610 rows under its ceiling (pipeline
# audit F-2). Off, nothing changes; on, step 9e records and prunes nothing and
# engine_health reads it as a decision, not the halt it fails the run on.
check("the flag is off by default", not pc.recording_paused({}))
check("only an affirmative value turns it on",
      all(pc.recording_paused({pc.PAUSE_ENV: v}) for v in ("1", "true", "YES", "on"))
      and not any(pc.recording_paused({pc.PAUSE_ENV: v}) for v in ("", "0", "false", "no")))
pc.GATE_SIGHTINGS = 1   # admit on first sighting, as sections 1-6 do
conn = fresh()
rep_on = pc.record_daily(conn, [{"source_id": "a", "full_text": BODY}], day0)
pc.GATE_SIGHTINGS = REAL_GATE
check("unset, a run records as before", rep_on["written"] > 0 and not rep_on.get("paused"),
      str(rep_on))
before = conn.execute("select count(*) from outlet_phrase_counts").fetchone()[0]
os.environ[pc.PAUSE_ENV] = "1"
pc.DAILY_MAX_ROWS = before - 1      # a table past its ceiling: would halt if recording
try:
    rep_p = pc.record_daily(conn, [{"source_id": "p", "full_text": BODY}],
                            "2026-10-15T11:00:00Z")
finally:
    pc.DAILY_MAX_ROWS = saved
    os.environ.pop(pc.PAUSE_ENV, None)
after = conn.execute("select count(*) from outlet_phrase_counts").fetchone()[0]
check("paused, the run records nothing", not phrases_for(conn, "p") and rep_p["written"] == 0)
check("paused, it prunes nothing either", after == before and rep_p["pruned"] == 0,
      f"{before} -> {after}")
check("paused is reported as paused, not halted",
      rep_p.get("paused") is True and rep_p["halted"] is False, str(rep_p))
paused_db = sqlite3.connect(":memory:")
os.environ[pc.PAUSE_ENV] = "1"
try:
    rep_empty = pc.record_daily(paused_db, [{"source_id": "p", "full_text": BODY}], day0)
finally:
    os.environ.pop(pc.PAUSE_ENV, None)
check("paused on a file with no table yet, it creates nothing",
      rep_empty.get("paused") and not paused_db.execute(
          "select count(*) from sqlite_master").fetchone()[0])

# --- 9b. the committed decision file pauses as the env var does (2026-12-17) --
import tempfile as _tf
with _tf.TemporaryDirectory() as _d:
    _on = pathlib.Path(_d, "on.json"); _on.write_text('{"paused": true}')
    _off = pathlib.Path(_d, "off.json"); _off.write_text('{"paused": false}')
    _bad = pathlib.Path(_d, "bad.json"); _bad.write_text("not json")
    check("a decision file saying paused pauses",
          pc.recording_paused({}, pause_file=_on))
    check("paused false, malformed or missing does not pause",
          not pc.recording_paused({}, pause_file=_off)
          and not pc.recording_paused({}, pause_file=_bad)
          and not pc.recording_paused({}, pause_file=pathlib.Path(_d, "none.json")))
    pc.PAUSE_FILE = _on
    try:
        rep_f = pc.record_daily(fresh(), [{"source_id": "f", "full_text": BODY}], day0)
    finally:
        pc.PAUSE_FILE = ROOT / "tests" / "_no_such_phrase_pause_file.json"
    check("with the decision file, the run reports paused and writes nothing",
          rep_f.get("paused") is True and rep_f["written"] == 0, str(rep_f))
_live = json.loads(_REAL_PAUSE_FILE.read_text()) if _REAL_PAUSE_FILE.exists() else {}
check("the committed decision file, when present, is well formed",
      not _REAL_PAUSE_FILE.exists() or isinstance(_live.get("paused"), bool),
      str(_live))

_spec = importlib.util.spec_from_file_location(
    "engine_health", ROOT / "pipeline" / "validation" / "engine_health.py")
eh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eh)
halted = {"phrase_counts": {"halted": True, "ceiling": 16_000_000}}
paused = {"phrase_counts": {"halted": False, "paused": True, "ceiling": 16_000_000,
                            "projection_warn": False}}
check("engine_health still fails a halted run", any("HALTED" in p for p in eh.budget_problems(halted)))
check("engine_health does not fail a paused run",
      not any("phrase" in p for p in eh.budget_problems(paused)), str(eh.budget_problems(paused)))
check("engine_health does not fail a paused run even if a halt was reported with it",
      not any("phrase" in p for p in eh.budget_problems(
          {"phrase_counts": {"halted": True, "paused": True}})))
check("engine_health says the recording is paused, as a warning",
      any("PAUSED" in w for w in eh.budget_warnings(paused)), str(eh.budget_warnings(paused)))
_main = (ROOT / "pipeline" / "main.py").read_text(encoding="utf-8")
check("main.py carries `paused` into engine.json's phrase_counts block",
      '"halted", "paused"' in _main)

# --- 7. The pipeline wires it before truncation, to its own file ------------
main_src = (ROOT / "pipeline" / "main.py").read_text(encoding="utf-8")
i_rec = main_src.find("_pc.record_daily(")
i_trunc = main_src.find("# Step 10: Truncate full_text")
check("main.py calls record_daily before the step-10 truncation", 0 < i_rec < i_trunc)
check("main.py writes to VOID_PHRASE_DB, not the state DB",
      'os.environ.get("VOID_PHRASE_DB")' in main_src)
wf = (ROOT / ".github" / "workflows" / "pipeline.yml").read_text(encoding="utf-8")
check("the pipeline workflow sets VOID_PHRASE_DB and persists the file",
      "VOID_PHRASE_DB: phrase_counts.db" in wf and "void-phrase-snapshot" in wf
      and "void-phrases-v1-" in wf)

if _PAUSE_ENV_AT_START is not None:
    os.environ["PHRASE_RECORDING_PAUSED"] = _PAUSE_ENV_AT_START

if failures:
    print(f"\nFAIL  {len(failures)} daily phrase-count check(s)")
    sys.exit(1)
print("\nPASS  the daily phrase counts are bounded by what the derivation can use")
