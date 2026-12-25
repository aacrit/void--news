#!/usr/bin/env python3
"""Rigor: the coverage numbers are honest, and the floors can fail.

Rev 86 WS-G (docs/proposals/FACTUAL-RIGOR-PLAN-2026-10-02.md, section 1 and
gap 8). `pipeline/validation/rigor.py` measures, per product, the share of
published sentences carrying an anchor an enforced deterministic rule checked
against source evidence, and holds the floors a run must clear before its data
commit. Internal only from 2026-10-03 until the CEO approved publishing it
(Move 2): rigor.json, cuts.json and the series are now read at
build time by /standards (frontend/app/lib/standards.ts), and
scripts/verify_sections.py ST-01..ST-06 check the served page against them.

Default mode (auto-merge):
  - the committed rigor.json carries no string over twelve words, and when it
    describes the committed feed its per-product counts and floors recompute
    exactly from the committed outputs (a stale file is a warning here, since
    a branch carries whatever main's last pipeline run wrote);
  - the series row for that feed exists;
  - every floor fails on a planted defect and holds without it:
      F-1  a number in no source, a quotation in no source, a sentence that
           opens on another story, on a card or a point, against a confirmable
           record; and the SAME finding against a format-2 record, a stub
           record or an export-stage record is "cannot confirm", never a
           failure;
      F-2  a shipped card with no record; a fresh card whose record was built
           after truncation;
      F-3  a TL;DR, Opinion or On Air shipped whose grounding did not complete
           and is not labelled, or that carries no flag at all after the flag
           existed (CEO, 2026-10-03: ship labelled, never withhold);
      F-5  a correction with no gate, a gate that is advisory or names no
           file, a correction the export did not apply;
  - verify_production's served-card check fails the planted card and reports
    the stub one;
  - the run counters are a no-op outside a run and keep no prose.

--floors (pipeline.yml, after rigor.py --write, before the data commit):
the same, except the committed rigor.json MUST describe this feed, and the
floors are asserted on this run's data.

    python3 tests/test_rigor.py [--floors]
"""
from __future__ import annotations

import copy
import csv
import io
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from pipeline.editorial import grounding as G  # noqa: E402
from pipeline.validation import rigor  # noqa: E402

FLOORS = "--floors" in sys.argv
failures: list[str] = []
warnings: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'ok' if cond else 'FAIL'}] {name}" + (f": {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def long_strings(node, path=""):
    if isinstance(node, str):
        if len(node.split()) > rigor.MAX_WORDS:
            yield path, node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from long_strings(k, f"{path}.<key>")
            yield from long_strings(v, f"{path}.{k}")
    elif isinstance(node, list):
        for v in node:
            yield from long_strings(v, f"{path}[]")


# ===================================================================== fixtures
SOURCE = ("Officials said 312 people were evacuated from the valley on Tuesday. "
          "The governor said \"we will rebuild every home that was lost\" at a briefing. "
          "Rescue teams from Operation Safe Harbor moved 312 people by evening.")
CARD_OK = ("Officials said 312 people were evacuated from the valley on Tuesday. "
           "The governor said \"we will rebuild every home that was lost\" at a briefing.")


def article(i: int, full_text: str = SOURCE) -> dict:
    return {"id": f"a{i}", "url": f"https://example.org/{i}", "title": "Valley evacuated",
            "summary": "", "full_text": full_text}


def card(cid: str, summary: str = CARD_OK, points=None, title="Valley Evacuated After Floods") -> dict:
    return {"id": cid, "title": title, "summary": summary, "summary_tier": "flash",
            "source_count": 5, "consensus_points": list(points or []),
            "divergence_points": []}


def tree(cards: list[dict], records: dict[str, dict], built_at="2026-10-03T12:00:00Z",
         run: dict | None = None) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp(prefix="rigor-"))
    (d / G.DIRNAME).mkdir()
    (d / "feed.json").write_text(json.dumps({"clusters": cards, "builtAt": built_at}))
    for cid, rec in records.items():
        (d / G.DIRNAME / f"{cid}.json").write_text(json.dumps(rec))
    if run is not None:
        (d / rigor.RUN_NAME).write_text(json.dumps(run))
    return d


def pre_record(cid: str, stub: bool = False) -> dict:
    arts = [article(i) for i in range(3)]
    rec = G.build_record(cid, arts, stage=G.STAGE_PRE)
    if stub:
        rec["articles"][0]["stub"] = True
    return rec


def as_format2(rec: dict) -> dict:
    r = copy.deepcopy(rec)
    r["format"] = 2
    r.pop("contexts", None)
    r.pop("junctions", None)
    return r


def floors_for(build: pathlib.Path, brief=None, corr=None, label_wired=lambda p: True):
    feed = json.loads((build / "feed.json").read_text())
    run = rigor.run_counters(build, feed.get("builtAt"))
    audit = rigor.audit_feed(feed, build, rigor.fresh_ids(run))
    return rigor.floors(audit, run, brief, corr or {"ungated": [], "unapplied": 0},
                        label_wired=label_wired), audit


# ===================================================================== F-1
print("\n-- F-1: confirmed grounded findings on shipped cards and points")
cid = "11111111-0000-0000-0000-000000000001"
fl, audit = floors_for(tree([card(cid)], {cid: pre_record(cid)}))
check("F-1 holds on a clean card against a confirmable record", not fl["F-1"], str(fl["F-1"]))
check("the clean record is confirmable", audit["cards"][0]["state"] == rigor.CONFIRMABLE,
      audit["cards"][0]["state"])

planted_number = CARD_OK + " The flood destroyed 4,419 homes."
fl, _ = floors_for(tree([card(cid, planted_number)], {cid: pre_record(cid)}))
check("F-1 fails a number in no source (E-13)", any("E-13 absent" in x for x in fl["F-1"]), str(fl))

planted_quote = CARD_OK + " The mayor said \"nobody will ever be forgotten here again\" afterwards."
fl, _ = floors_for(tree([card(cid, planted_quote)], {cid: pre_record(cid)}))
check("F-1 fails a quotation in no source (E-14)", any("E-14 absent" in x for x in fl["F-1"]), str(fl))

planted_shift = CARD_OK + " Separately, a concert in the capital was cancelled."
fl, _ = floors_for(tree([card(cid, planted_shift)], {cid: as_format2(pre_record(cid))}))
check("F-1 fails a sentence that opens on another story (E-16), whatever the record",
      any("E-16" in x for x in fl["F-1"]), str(fl))

fl, _ = floors_for(tree([card(cid, points=["Outlets agree 9,999 homes were lost."])],
                        {cid: pre_record(cid)}))
check("F-1 fails a point carrying a number in no source", any("point 0 E-13" in x for x in fl["F-1"]), str(fl))

fl, _ = floors_for(tree([card(cid, points=["Separately, markets fell."])], {cid: pre_record(cid)}))
check("F-1 fails a point that opens on another story", any("point 0 E-16" in x for x in fl["F-1"]), str(fl))

fl, audit = floors_for(tree([card(cid, points=[
    "Sources differ in political framing by 31 points of lean"])], {cid: pre_record(cid)}))
check("a machine-written point (Void's own measurement) is not audited",
      not fl["F-1"] and not audit["cards"][0]["findings"], str(fl))

for label, rec in (("a format-2 record", as_format2(pre_record(cid))),
                   ("a stub record behind a card not written this run", pre_record(cid, stub=True)),
                   ("an export-stage record", G.build_record(cid, [article(i) for i in range(3)],
                                                             stage=G.STAGE_EXPORT))):
    fl, audit = floors_for(tree([card(cid, planted_number)], {cid: rec}))
    st = [f["status"] for f in audit["cards"][0]["findings"]]
    check(f"the same number against {label} is cannot confirm, never a failure",
          not fl["F-1"] and st == ["cannot confirm"], f"{fl['F-1']} {st}")

# A fresh card read the stub it was written from, so a stub row is covered.
run_ok = {"startedAt": "2026-10-03T10:00:00Z", "stage2": {"fresh_ids": [cid]}}
fl, audit = floors_for(tree([card(cid, planted_number)], {cid: pre_record(cid, stub=True)},
                            run=run_ok))
check("a stub row behind a FRESH card is covered, so the finding is confirmed",
      any("E-13 absent" in x for x in fl["F-1"]), f"{fl} {audit['cards'][0]['state']}")

# A row written before 2026-12-07 shared one 3,000-character budget across title,
# summary and body, so 1,800 characters of title and summary left 1,200 of a
# 4,000-character body: short of the 2,200 the writer read.
legacy_cap = {"cluster": cid, "format": 3, "stage": G.STAGE_PRE, "articles": [
    {"id": "a9", "chars": 5800, "bodyChars": 4000, "truncated": True, "stub": False}]}
check("a legacy record whose shared cap falls short of the writer's window cannot confirm",
      rigor.evidence_state(legacy_cap, True) == "index cap below writer window",
      rigor.evidence_state(legacy_cap, True))

# Closing it (2026-12-07). The 2026-12-06 shape: a long RSS summary in front of
# a body whose figure sits inside the writer's 2,200 characters but past where
# the old shared budget stopped. Card 105119c9 ("30-kilometer coastal
# corridor") was in exactly this state.
FILLER = "Crews worked along the river through the night while residents waited. "
LONG_SUMMARY = "Residents of the valley waited for news through the night. " * 25
late_body = (FILLER * 22 + "Officials said 518 homes were inspected on Wednesday. "
             "The mayor said \"every single family will have a roof by winter\" there. "
             + FILLER * 20)
late = dict(article(9, late_body), summary=LONG_SUMMARY)
at = late_body.index("518")
old_body_budget = G.PER_ARTICLE_CHARS - (len(late["title"]) + 1 + len(LONG_SUMMARY.strip()) + 1)
check("fixture: the figure sits inside the writer's window and past the old shared cap",
      old_body_budget < at < G.WRITER_BODY_CHARS, f"{old_body_budget} {at}")
rec_late = G.build_record(cid, [late, article(1), article(2)], stage=G.STAGE_PRE)
check("a per-passage record covers what the writer read, so it can confirm",
      rigor.evidence_state(rec_late, True) == rigor.CONFIRMABLE,
      rigor.evidence_state(rec_late, True))
check("the row says how much of the body it indexed, and the summary was not cut",
      rec_late["articles"][0]["bodyIndexed"] >= G.WRITER_BODY_CHARS
      and "summaryIndexed" not in rec_late["articles"][0])

late_ok = (CARD_OK + " Officials said 518 homes were inspected on Wednesday."
           " The mayor said \"every single family will have a roof by winter\" there.")
fl, audit = floors_for(tree([card(cid, late_ok)], {cid: rec_late}))
check("a number and a quotation found only past the old cap are now confirmed present",
      not fl["F-1"] and not audit["cards"][0]["findings"],
      f"{fl['F-1']} {audit['cards'][0]['findings']}")

late_bad = CARD_OK + " Officials said 581 homes were inspected on Wednesday."
fl, audit = floors_for(tree([card(cid, late_bad)], {cid: rec_late}))
check("a fabricated number in the same place is now FLAGGED, not cannot confirm",
      any("E-13 absent" in x for x in fl["F-1"])
      and all(f["status"] == "confirmed" for f in audit["cards"][0]["findings"]),
      f"{fl['F-1']} {audit['cards'][0]['findings']}")
late_quote = CARD_OK + " The mayor said \"every single family will have a home by spring\" there."
fl, _ = floors_for(tree([card(cid, late_quote)], {cid: rec_late}))
check("a fabricated quotation in the same place is now FLAGGED (E-14)",
      any("E-14 absent" in x for x in fl["F-1"]), str(fl["F-1"]))

# The same card against the same index read under the old shared-budget rule
# was "cannot confirm": the defect this closes.
legacy_late = copy.deepcopy(rec_late)
for r in legacy_late["articles"]:
    for k in ("bodyIndexed", "summaryIndexed", "summaryChars"):
        r.pop(k, None)
fl, audit = floors_for(tree([card(cid, late_bad)], {cid: legacy_late}))
check("under the old shared budget the same fabrication was only cannot confirm",
      not fl["F-1"] and audit["cards"][0]["state"] == "index cap below writer window",
      f"{fl['F-1']} {audit['cards'][0]['state']}")

# A summary-only article (no body): the writer read the summary whole, so a
# summary cut short of that cannot confirm.
no_body = dict(article(8, ""), summary="z " * (G.PASSAGE_CHARS + 200))
rec_nb = G.build_record(cid, [no_body], stage=G.STAGE_PRE)
check("a summary-only row cut short of the summary the writer read cannot confirm",
      rigor.evidence_state(rec_nb, True) == "index cap below writer window",
      rigor.evidence_state(rec_nb, True))

cid2 = "11111111-0000-0000-0000-000000000002"
point_rival = "The Operation Weekly says 312 people were moved."
fl, audit = floors_for(tree([card(cid2, points=[point_rival])], {cid2: pre_record(cid2)}))
kinds = {(f["kind"], f["status"]) for f in audit["cards"][0]["findings"]}
check("a point's number beside an outlet name is advisory, not a failure",
      not fl["F-1"] and kinds == {("misattached", "advisory")}, f"{kinds}")
fl, audit = floors_for(tree([card(cid2, CARD_OK + " " + point_rival)], {cid2: pre_record(cid2)}))
kinds = {(f["kind"], f["status"]) for f in audit["cards"][0]["findings"]}
check("the same attachment on the CARD is reported as cannot confirm, never a failure (A3)",
      not fl["F-1"] and kinds == {("misattached", "cannot confirm")}, f"{fl['F-1']} {kinds}")

# Shipped = the displayed cards plus the "More stories" band (feed.json). The
# first bench card past both is audited and reported, never failed.
_cfg = json.loads(rigor.FEED_CONFIG.read_text(encoding="utf-8"))
n_ship = int(_cfg["displayed"]) + int(_cfg.get("moreStories") or 0)
bench = [card(f"22222222-0000-0000-0000-0000000000{i:02d}") for i in range(n_ship + 1)]
bench[n_ship]["summary"] = planted_number
recs = {c["id"]: pre_record(c["id"]) for c in bench}
fl, audit = floors_for(tree(bench, recs))
check("a card past the shipped set is reported, never failed",
      not fl["F-1"] and any(f["status"] == "confirmed" for f in audit["cards"][n_ship]["findings"])
      and not audit["cards"][n_ship]["shipped"], str(fl["F-1"]))
bench[n_ship - 1]["summary"] = planted_number
fl, _ = floors_for(tree(bench, recs))
check("a card in the More stories band is held to F-1 like a displayed card",
      bool(fl["F-1"]), str(fl["F-1"]))

# ===================================================================== F-2
print("\n-- F-2: evidence exists for every shipped card")
fl, _ = floors_for(tree([card(cid)], {}))
check("F-2 fails a shipped card with no record", bool(fl["F-2"]), str(fl))
exp = G.build_record(cid, [article(i) for i in range(3)], stage=G.STAGE_EXPORT)
fl, _ = floors_for(tree([card(cid)], {cid: exp}, run=run_ok))
check("F-2 fails a fresh card whose record was built after truncation",
      any("fresh card" in x for x in fl["F-2"]), str(fl))
fl, _ = floors_for(tree([card(cid)], {cid: pre_record(cid)}, run=run_ok))
check("F-2 holds for a fresh card with a pre-truncation record", not fl["F-2"], str(fl))
stale_run = {"startedAt": "2026-09-30T10:00:00Z", "stage2": {"fresh_ids": [cid]}}
fl, _ = floors_for(tree([card(cid)], {cid: exp}, run=stale_run))
check("run counters from another run are not read as this run's", not fl["F-2"], str(fl))

# ===================================================================== F-3
print("\n-- F-3: a derived product that shipped unverified is labelled")
d = tree([card(cid)], {cid: pre_record(cid)})
base = {"tldr_text": "One. Two.", "opinion_text": "Three.", "audio_url": "/a.mp3",
        "audio_script": "## STORY 1 | X\nA: Four.", "created_at": "2026-10-04T10:00:00Z",
        "generator": "gemini-flash"}
ok_brief = dict(base, grounding_ran={"tldr": True, "opinion": True, "onair": True})
fl, _ = floors_for(d, brief=ok_brief)
check("F-3 holds when every pass completed", not fl["F-3"], str(fl["F-3"]))
lab = dict(base, grounding_ran={"tldr": False, "opinion": True, "onair": False})
fl, _ = floors_for(d, brief=lab, label_wired=rigor._label_wired)
check("F-3 holds when an unverified product is labelled (the real frontend wiring)",
      not fl["F-3"], str(fl["F-3"]))
fl, _ = floors_for(d, brief=lab, label_wired=lambda p: False)
check("F-3 fails an unverified product with no label",
      sorted(x.split()[0] for x in fl["F-3"]) == ["onair", "tldr"], str(fl["F-3"]))
fl, _ = floors_for(d, brief=dict(base))
check("F-3 fails a product with no flag after the flag existed", len(fl["F-3"]) == 3, str(fl["F-3"]))
fl, _ = floors_for(d, brief=dict(base, created_at="2026-10-02T21:30:27Z"))
check("a brief written before the flag existed is reported, not failed", not fl["F-3"], str(fl["F-3"]))
fl, _ = floors_for(d, brief=dict(base, generator="stub-on-failure:RuntimeError",
                                 tldr_text="Daily brief unavailable. See top stories."))
check("the stub row (no facts) is not a product", not fl["F-3"], str(fl["F-3"]))
fl, _ = floors_for(d, brief=dict(base, grounding_ran=json.dumps({"tldr": True, "opinion": True,
                                                                  "onair": True})))
check("a flag stored as a JSON string is read", not fl["F-3"], str(fl["F-3"]))
check("the frontend wires the label for every product",
      all(rigor._label_wired(p) for p in rigor.DERIVED))

# ===================================================================== F-5
print("\n-- F-5: every correction is applied and names its gate")
feed = {"clusters": [card(cid, "A. The wrong sentence. B.")]}
edit = {"field": "summary", "find": "The wrong sentence. ", "replace": ""}
good = [{"cluster": cid, "date": "t", "reason": "r", "gate": "E-13", "edits": [edit]}]
r = rigor.corrections_report({"clusters": [card(cid, "A. B.")]}, [], good)
check("F-5 holds for an applied, gated correction", not r["ungated"] and not r["unapplied"], str(r))
r = rigor.corrections_report(feed, [], good)
check("F-5 fails a correction the export did not apply", r["unapplied"] == 1, str(r))
for label, gate in (("no gate", None), ("an advisory rule", "E-07"),
                    ("a file that does not exist", "tests/test_nothing_here.py"), ("an empty list", [])):
    entry = dict(good[0])
    if gate is None:
        entry.pop("gate")
    else:
        entry["gate"] = gate
    r = rigor.corrections_report({"clusters": []}, [], [entry])
    check(f"F-5 fails a correction naming {label}", r["ungated"] == [0], str(r))
r = rigor.corrections_report({"clusters": []}, [], [dict(good[0], gate=["E-16", "tests/test_rigor.py"])])
check("a gate list resolves when every gate does", not r["ungated"], str(r))
committed = rigor.corrections_report({"clusters": []}, [])
check("every committed correction names a gate that resolves", not committed["ungated"],
      str(committed["ungated"]))

# ===================================================================== coverage
print("\n-- coverage: counted with the checks' own splitters")
summary = ("Officials said 312 people were evacuated. Rain fell all week. "
           "The governor said \"we will rebuild every home that was lost\" at a briefing.")
c = card(cid, summary)
cov = rigor.card_coverage([c], {"cards": [{"id": cid, "state": rigor.CONFIRMABLE}]})
check("card summary: 3 sentences, 2 anchored, 2 checked",
      (cov["card_summary"]["sentences"], cov["card_summary"]["anchored"],
       cov["card_summary"]["checked"]) == (3, 2, 2), str(cov["card_summary"]))
cov = rigor.card_coverage([c], {"cards": [{"id": cid, "state": "stub rows, card not fresh"}]})
check("an unconfirmable card's anchors are anchored, not checked",
      cov["card_summary"]["checked"] == 0 and cov["card_summary"]["anchored"] == 2)
script = ("## OPEN\nA: From Void News, this is On Air. It's Friday, October second.\n\n"
          "## MENU\nA: On the desk today.\n\n## STORY 1 | X\nA: Officials evacuated "
          "three hundred twelve people. Rain fell.\n\n## CLOSE\nA: That's On Air from Void News."
          "\n\n## SAY\nGeffray = zhef-ray")
sents = rigor.onair_sentences(script)
check("On Air: the formulas, OPEN, CLOSE and SAY are not counted",
      sents == ["Officials evacuated three hundred twelve people.", "Rain fell."], str(sents))
dc = rigor.derived_coverage(dict(base, audio_script=script,
                                 grounding_ran={"tldr": True, "opinion": False, "onair": True}))
check("On Air: a spoken number is an anchor, checked when grounding ran",
      (dc["onair"]["anchored"], dc["onair"]["checked"]) == (1, 1), str(dc["onair"]))
check("a product whose grounding did not run has nothing checked",
      dc["opinion"]["checked"] == 0)
check("reason classes are labels, not sentences",
      [rigor.reason_class(x) for x in (
          "E-13 4419 is in no source", "number '20 percent' is not in this story's text",
          "E-16 opens on another story", "names another story that has its own paragraph",
          "a hedge stands in for attribution (E-15)", "weekday 'Friday' is not in this story's text")]
      == ["number", "number", "other story", "other story", "hedge", "date"])

# ===================================================================== hooks
print("\n-- run counters")
os.environ.pop(rigor.RUN_ENV, None)
tmp = pathlib.Path(tempfile.mkdtemp(prefix="rigor-run-"))
before = (rigor.BUILD / rigor.RUN_NAME).read_bytes() if (rigor.BUILD / rigor.RUN_NAME).exists() else None
rigor.note_run("onair", {"grounding_ran": True})
after = (rigor.BUILD / rigor.RUN_NAME).read_bytes() if (rigor.BUILD / rigor.RUN_NAME).exists() else None
check("note_run outside a run writes nothing", before == after)
rigor.start_run(tmp)
rigor.note_run("brief", {"cuts_by_reason": {"number": 2},
                         "why": "a sentence the writer should never have kept in the brief at all"})
blob = json.loads((tmp / rigor.RUN_NAME).read_text())
check("start_run then note_run records the section", blob["brief"]["cuts_by_reason"] == {"number": 2})
check("the counters keep no string over twelve words", not list(long_strings(blob)), str(blob))
os.environ.pop(rigor.RUN_ENV, None)

# ===================================================================== served
print("\n-- verify_production: the served cards against the committed index")
import verify_production as vp  # noqa: E402

page = vp.Page(
    '<span class="story-card__headline-text">Valley Evacuated After Floods</span>'
    f'<p class="story-card__summary">{planted_number}</p>')
vp.GROUNDING_REPORT.clear()
out = vp.check_served_grounding(page, tree([card(cid, planted_number)], {cid: pre_record(cid)}))
check("a served card carrying a number in no source fails the served gate",
      any("E-13" in x for x in out), str(out))
vp.GROUNDING_REPORT.clear()
out = vp.check_served_grounding(page, tree([card(cid, planted_number)],
                                           {cid: pre_record(cid, stub=True)}))
check("against a stub record it is reported, never failed",
      not out and any("cannot confirm" in x for x in vp.GROUNDING_REPORT), str(vp.GROUNDING_REPORT))
vp.GROUNDING_REPORT.clear()

print("\n-- verify_sections ST-06: /standards never calls a cut confirmed wrong")
import verify_sections as vs  # noqa: E402

check("ST-06 fails the old cut line",
      vs.confirmed_wrong_of_cut("At the final check: 6 lines confirmed wrong and cut, from these stories."))
check("ST-06 fails a cut sentence it confirms as wrong",
      vs.confirmed_wrong_of_cut("A sentence it confirms as wrong is cut and the rest of the story ships."))
check("ST-06 holds on F-1's own floor and the new cut line",
      not vs.confirmed_wrong_of_cut(
          "F-1 No number, quotation or change of subject on a shipped story is confirmed wrong. "
          "6 lines the check could not stand behind were cut, from these stories."))

# ===================================================================== committed
print("\n-- the committed rigor.json and series")
OUT = rigor.BUILD / rigor.OUT_NAME
check("frontend/build-data/rigor.json exists", OUT.exists())
if OUT.exists():
    committed_r = json.loads(OUT.read_text(encoding="utf-8"))
    prose = list(long_strings(committed_r))
    check("rigor.json carries no string over twelve words", not prose, str(prose[:2]))
    feed_now = json.loads((rigor.BUILD / "feed.json").read_text(encoding="utf-8"))
    fresh_r = rigor.compute()
    same_feed = committed_r.get("builtAt") == feed_now.get("builtAt")
    if FLOORS:
        check("rigor.json describes this run's feed (run rigor.py --write first)", same_feed,
              f"{committed_r.get('builtAt')} vs {feed_now.get('builtAt')}")
    elif not same_feed:
        warnings.append(f"rigor.json describes {committed_r.get('builtAt')}, the feed is "
                        f"{feed_now.get('builtAt')}: the next pipeline run rewrites it")
    if same_feed:
        for p in rigor.PRODUCTS:
            a, b = committed_r["products"][p], fresh_r["products"][p]
            check(f"{p} counts recompute from the committed outputs",
                  all(a.get(k) == b.get(k) for k in ("sentences", "anchored", "checked")),
                  f"committed {a.get('sentences')}/{a.get('anchored')}/{a.get('checked')}, "
                  f"recomputed {b.get('sentences')}/{b.get('anchored')}/{b.get('checked')}")
        check("the committed floors are the recomputed floors",
              committed_r.get("floors") == fresh_r["floors"], f"{committed_r.get('floors')}")
        rows = list(csv.DictReader(io.StringIO(rigor.SERIES.read_text(encoding="utf-8")))) \
            if rigor.SERIES.exists() else []
        check("docs/data/rigor-series.csv has this run's row",
              any(r.get("built_at") == str(feed_now.get("builtAt")) for r in rows))
        check("the series header is the declared one",
              rigor.SERIES.exists() and rigor.SERIES.read_text().splitlines()[0]
              == ",".join(rigor.SERIES_COLUMNS))
    run_file = rigor.BUILD / rigor.RUN_NAME
    if run_file.exists():
        check("rigor-run.json keeps no string over twelve words",
              not list(long_strings(json.loads(run_file.read_text()))))

# ============================================================ glued units
# 2026-12-07: "30km" is read as 30. A record written before that never indexed
# glued figures, so E-13 does not ask one of it, and a sentence whose only
# anchor is such a figure must not be counted as checked against that record.
print("\n-- glued units: a sentence is checked only when E-13 can ask it")
_glued = "Troops held a 30km stretch."
check("a glued figure is a number anchor", rigor.anchors(_glued) == {"number"})
check("against a record that indexed glued units it is checked",
      rigor._tally([_glued], rigor.CARD_ANCHORS, False, True, True)["checked"] == 1)
check("against an older record it is anchored and not checked",
      rigor._tally([_glued], rigor.CARD_ANCHORS, False, True, False)
      == {**rigor._tally([_glued], rigor.CARD_ANCHORS, False, True, False),
          "anchored": 1, "checked": 0})
check("a plain figure beside it is still checked against an older record",
      rigor._tally(["Troops held 30 km, a 30km stretch."], rigor.CARD_ANCHORS,
                   False, True, False)["checked"] == 1)

_spelled = "Rioters injured forty-three officers."
check("a spelled figure of ten or more is a number anchor (A4)",
      rigor.anchors(_spelled) == {"number"})
check("against a record that read spelled numbers it is checked; against an older "
      "one it is anchored and not checked",
      rigor._tally([_spelled], rigor.CARD_ANCHORS, False, True, True, True)["checked"] == 1
      and rigor._tally([_spelled], rigor.CARD_ANCHORS, False, True, True, False)["checked"] == 0)

# ===================================================================== A5
# Every cut is counted where its reason is (A5, 2026-12-25). /standards printed
# 24 sentences cut by reason against 22 cut on 2026-12-24, and 18 against 15
# on 12-20: Stage 2 reasoned the cuts on a regenerated card and never counted
# them. Asserted two ways: in the source, every reason tally in Stage 2 sits
# beside a count of the same cuts; in the committed run counters, for Stage 2,
# the brief and On Air, the reasons sum to the count.
print("\n-- A5: cuts by reason sum to the cuts")
import re as _re  # noqa: E402
_s2 = (ROOT / "pipeline" / "editorial" / "stage2.py").read_text(encoding="utf-8")
def _unpaired_tallies(src: str) -> list[str]:
    """Reason tallies in Stage 2 with no count of the same cuts within 4 lines."""
    lines = src.split("\n")
    out = []
    for i, line in enumerate(lines):
        m = _re.search(r'_rigor_reasons\(out\["cuts_by_reason"\], (\w+)\)', line)
        if not m:
            continue
        near = "\n".join(lines[max(0, i - 4):i + 5])
        if f'out["cut_sentences"] += len({m.group(1)})' not in near:
            out.append(f"line {i + 1}: {m.group(1)}")
    return out


check("stage2: every reason tally is beside a count of the same cuts",
      "_rigor_reasons(out" in _s2 and not _unpaired_tallies(_s2), str(_unpaired_tallies(_s2)))
_planted = _s2.replace('                out["cut_sentences"] += len(_cuts)\n', "", 1)
check("(planted) the 2026-12-24 shape, a regenerated card's cuts reasoned and not "
      "counted, is caught", _planted != _s2 and bool(_unpaired_tallies(_planted)))
# The one run committed before this fix (2026-12-24, 24 against 22) is the
# defect itself: reported, and the next run replaces it.
_PRE_A5 = "2026-12-24T12:44:46Z"
_run = rigor._load(rigor.BUILD / rigor.RUN_NAME) or {}
for _sec in ("stage2", "brief", "onair"):
    _x = _run.get(_sec) or {}
    if "cut_sentences" not in _x:
        continue
    _ok = sum((_x.get("cuts_by_reason") or {}).values()) == _x["cut_sentences"]
    if not _ok and _sec == "stage2" and _run.get("startedAt") == _PRE_A5:
        warnings.append(f"rigor-run.json {_sec}: {_x['cuts_by_reason']} against "
                        f"{_x['cut_sentences']} cut, the pre-A5 run; the next run replaces it")
        continue
    check(f"rigor-run.json {_sec}: cuts by reason sum to cut_sentences", _ok,
          f"{_x.get('cuts_by_reason')} against {_x.get('cut_sentences')}")

# ===================================================================== this run
print("\n-- the floors on the committed data")
real = rigor.compute()
print(rigor.format_summary(real))
for floor, lines in sorted(real["floorDetail"].items()):
    for line in lines:
        print(f"      {floor}: {line}")
for floor in ("F-1", "F-2", "F-3", "F-5"):
    check(f"{floor} holds on the committed data", real["floors"][floor] == "pass",
          real["floors"][floor])

for w in warnings:
    print(f"[warn] {w}")
if failures:
    print(f"\nFAIL  {len(failures)} rigor check(s): {failures[:5]}")
    sys.exit(1)
print(f"\nPASS  rigor{' floors' if FLOORS else ''}: the numbers recompute and every floor "
      f"can fail")
