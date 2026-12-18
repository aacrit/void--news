#!/usr/bin/env python3
"""End-to-end regression test for the editorial half of the pipeline.

Runs 8c through 8f plus the static export against a synthetic state DB built
from committed snapshots (tests/build_test_db.py), with no LLM key so nothing
is generated and nothing is spent. It exists because three defects shipped that
only an end-to-end run would have caught:

  * the holistic re-rank wrote ZERO rows for weeks (partial-row upsert failed
    the title NOT NULL check) while the run summary said "Errors: 0";
  * the printed edition and the displayed feed were selected by different
    predicates and drifted, so the last cards of six consecutive editions
    shipped "/?story=" homepage links;
  * nothing asserted the printed edition size at all.

Each assertion below is one of those. Needs the pipeline requirements
(spaCy, numpy, scikit-learn) but no network and no secrets.

Run: python tests/test_editorial_stage.py
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

from utils.display_window import filter_displayable  # noqa: E402
from utils.feed_config import ARCHIVE_CAP, DISPLAYED  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
from build_test_db import build  # noqa: E402


def run(cmd: list[str], env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, env={**os.environ, **env},
                          capture_output=True, text=True, timeout=1800)


class _Store:
    """The two calls Stage 2's repairs make on the store, recorded."""

    def __init__(self):
        self.writes: list[tuple[str, dict]] = []
        self._fields: dict = {}

    def table(self, _name):
        return self

    def update(self, fields):
        self._fields = fields
        return self

    def eq(self, _col, cid):
        self.writes.append((cid, self._fields))
        return self

    def execute(self):
        return None


# Real cards, 2026-12-10..16. The orphan ledes are the text the cut left.
HOCHUL = {
    "title": "Governor Kathy Hochul Announces New Subway Safety Investments Following Fatal Attack",
    "summary": ("The security push follows the death of forty-two-year-old Chinese immigrant chef "
                "Jacky Liang, who was attacked and beaten by three minors on a Brooklyn subway "
                "platform on November 25. Seventeen-year-old Naizaya Gaddist pleaded not guilty "
                "to second-degree murder."),
    "consensus_points": ["Governor Kathy Hochul announced a 350 million dollar investment to install "
                         "modern fare gates across two hundred subway stations by 2029."],
}
IRAN = {
    "title": "Iran Reports Tanker Strike and Directs Armed Forces to Break US Naval Blockade",
    "summary": ("The incident follows statements from Supreme National Security Council Secretary "
                "Mohsen Rezaei, who announced that Iran has issued orders to its armed forces. "
                "Shipping insurers raised premiums for the strait on Monday."),
    "consensus_points": ["An oil tanker struck a naval mine in the eastern part of the Strait of "
                         "Hormuz, caught fire, and halted its voyage."],
}
DEATH_ROW = {
    "title": "California Supreme Court Signals Shortfall in Newsom Death Sentence Commutations",
    "summary": ("This legal limitation directly governs 382 of the 548 condemned inmates. "
                "Chief Justice Patricia Guerrero notified the governor on Friday."),
    "consensus_points": ["The California Supreme Court said the governor cannot commute the death "
                         "sentences of twice-convicted inmates without the court's recommendation."],
}
BBC = {
    "title": "Donald Trump Agrees to Deposition in BBC Defamation Lawsuit",
    "summary": ("However, the broadcaster declined to pay monetary damages, arguing the edit caused "
                "no actionable legal harm. Trump filed suit seeking at least five billion dollars."),
    "consensus_points": ["Donald Trump will be deposed under oath across seven hours on January 19 "
                         "and 20, 2027, in his 10 billion dollar lawsuit against the BBC."],
}
# Clean twins: the first draft of the rule flagged each; nothing may move.
WEF = {
    "title": "Christine Lagarde Elected as Next Chair of World Economic Forum",
    "summary": ("The board of trustees of the World Economic Forum voted unanimously on Friday to "
                "elect European Central Bank President Christine Lagarde. She takes the chair in "
                "January."),
    "consensus_points": ["Christine Lagarde was elected chair of the World Economic Forum board."],
}
MSF = {
    "title": "Israeli Strike Kills Two Doctors Without Borders Staff in Gaza",
    "summary": ("The medical humanitarian organization Doctors Without Borders stated that its "
                "premises were clearly marked. The strike hit the clinic at night."),
    "consensus_points": ["An Israeli strike killed two Doctors Without Borders staff in Gaza."],
}


def planted_after_cut() -> bool:
    """A2 and A4 (2026-12-16): after the grounded cut, Stage 2 cuts a kill-list
    sentence outside quotation marks and repairs a lede the cut orphaned with
    consensus point 1. Pure, so it runs without the harness."""
    from editorial import stage2
    from editorial import derived_grounding as dg
    from editorial import standard as std
    from validation.rigor import reason_class
    ok = True

    def check(cond: bool, msg: str) -> None:
        nonlocal ok
        print(f"{'PASS' if cond else 'FAIL'}: {msg}")
        ok = ok and cond

    for name, row in (("e5579882 Hochul", HOCHUL), ("1b91808b Iran", IRAN),
                      ("12-15 'This legal limitation'", DEATH_ROW), ("bbee027c BBC", BBC)):
        card = dict(row)
        store = _Store()
        kcut, lede = stage2._repair_after_cut(store, "cid", card, True)
        p1 = row["consensus_points"][0]
        check(lede == p1 and card["summary"] == f"{p1} {row['summary']}"
              and store.writes == [("cid", {"summary": card["summary"]})] and not kcut,
              f"E-20 after a cut: {name}'s orphan lede takes consensus point 1 ({card['summary'][:70]!r})")
        check(not std.orphan_lede(card["title"], card["summary"]),
              f"E-20 is quiet on {name} after the repair")
    # 12-15: the only point does not open the story; nothing moves, nothing is written.
    card = dict(DEATH_ROW, consensus_points=["The commutations were announced last week."])
    store = _Store()
    check(stage2._repair_after_cut(store, "cid", card, True) == ([], None)
          and card["summary"] == DEATH_ROW["summary"] and not store.writes,
          "E-20: 'This legal limitation' with no point naming the headline is left as it is")
    # No cut, no repair: a lede the writer composed is the critique's to judge.
    card = dict(IRAN)
    store = _Store()
    check(stage2._repair_after_cut(store, "cid", card, False) == ([], None) and not store.writes,
          "E-20 repairs only after a cut")
    for name, row in (("the WEF board of trustees", WEF), ("Doctors Without Borders", MSF)):
        card = dict(row)
        store = _Store()
        check(stage2._repair_after_cut(store, "cid", card, True) == ([], None) and not store.writes,
              f"E-20 clean twin: {name} is not touched after a cut")

    # A4: the kill list. Figurative "navigating" and "underscores" (12-10,
    # card 8, verbatim) in Void's voice are cut; the same word inside a
    # quotation is the speaker's and stays.
    nav = "The city is navigating economic uncertainty after the plant closed."
    und = "The exchange underscores strained relations between the two capitals."
    quoted = "The mayor said the city was \u201cnavigating a hard winter\u201d on Monday."
    keep = "Officials closed the bridge on Tuesday. Repairs will take three weeks."
    card = {"title": "City Closes Bridge for Repairs", "summary": f"{keep} {nav} {quoted} {und}",
            "consensus_points": []}
    store = _Store()
    kcut, lede = stage2._repair_after_cut(store, "cid", card, False)
    check([c.sentence for c in kcut] == [nav, und] and card["summary"] == f"{keep} {quoted}"
          and store.writes and lede is None,
          f"A4: kill-list sentences cut, the quoted word kept ({card['summary']!r})")
    check([reason_class(c.reason) for c in kcut] == ["kill list", "kill list"],
          f"A4: the cut is logged as its own reason class ({[c.reason for c in kcut]})")
    # The navigate family used literally is the story's fact, and reported
    # speech is the speaker's wording: both measured on the 30 days to 12-16,
    # where the bare finder would have cut 7 literal uses (12-01, card 13,
    # verbatim below) and Lapid's "paved the way" (12-15, card 12).
    for keep_me in ("Three oil tankers struck naval mines while attempting to navigate out of the "
                    "Strait of Hormuz, causing explosions and fires, according to the navy of Iran's "
                    "Revolutionary Guards.",
                    "State broadcaster footage showed rescue teams navigating icy roads and rural areas "
                    "amid sub-freezing conditions.",
                    "Foreign Minister Yair Lapid stated that the development paved the way for a "
                    "better future."):
        check(dg.cut_kill_list(f"{keep} {keep_me}") == (f"{keep} {keep_me}", []),
              f"A4: never cut: {keep_me[:60]!r}")
    # The wider PROHIBITED_TERMS list is not the kill list: sources say "crackdown".
    word = "Police announced a crackdown on illegal street racing on Friday."
    check(dg.cut_kill_list(f"{keep} {word}") == (f"{keep} {word}", []),
          "A4: 'crackdown' (PROHIBITED_TERMS, not the kill list) is never cut")
    # A kill-list cut that orphans the lede is repaired in the same pass.
    card = {"title": IRAN["title"], "consensus_points": IRAN["consensus_points"],
            "summary": f"The strike underscores rising tension in the strait. {IRAN['summary']}"}
    kcut, lede = stage2._repair_after_cut(_Store(), "cid", card, False)
    check(len(kcut) == 1 and lede == IRAN["consensus_points"][0]
          and card["summary"].startswith(IRAN["consensus_points"][0] + " The incident follows"),
          "A4 then A2: a kill-list cut that leaves an orphan lede is repaired")
    # A card is never emptied by the kill list.
    only = "The talks underscore the stakes for both sides."
    check(dg.cut_kill_list(only) == (only, []), "A4: a card the kill list would empty is left whole")
    # The dead import is gone.
    import inspect
    from summarizer import cluster_summarizer as cs
    check("_shared_check" not in inspect.getsource(cs), "the dead _shared_check import is removed")
    return ok


def planted_excerpt() -> bool:
    """CEO 2026-12-17: a rule-based card is an attributed excerpt and ranks
    after every written card. Pure, so it runs without the harness."""
    from editorial import excerpt as ex
    from utils.display_window import is_displayable, written_first, written_first_ranks
    ok = True

    def check(cond: bool, msg: str) -> None:
        nonlocal ok
        print(f"{'PASS' if cond else 'FAIL'}: {msg}")
        ok = ok and cond

    lede = ("Floodwaters forced the evacuation of about 40,000 residents from the "
            "river district on Tuesday, the regional governor said.")
    arts = [
        # Off-topic, top tier, earliest: never chosen over an on-topic member.
        {"id": "a0", "title": "Archaeologists find Roman coins", "source_name": "AP",
         "tier": "us_major", "published_at": "2026-12-17T01:00:00Z", "url": "https://x/0",
         "full_text": "Archaeologists working near the old harbour found a hoard of Roman "
                      "coins buried under a collapsed wall, the museum said on Monday."},
        # On-topic, but a dash in the lede, so the next source is tried.
        {"id": "a1", "title": "Flood evacuation ordered in river district", "source_name": "Wire One",
         "tier": "us_major", "published_at": "2026-12-17T02:00:00Z", "url": "https://x/1",
         "full_text": "RIVERTON \u2014 Floodwaters forced tens of thousands of residents from "
                      "their homes on Tuesday as the river rose past its record."},
        {"id": "a2", "title": "Flood evacuation in river district", "source_name": "The Daily",
         "tier": "international", "published_at": "2026-12-17T03:00:00Z", "url": "https://x/2",
         "full_text": lede + " Schools were closed. More rain is due."},
    ]
    pick = ex.pick_attributed_excerpt(arts, "Flood Forces Evacuation of River District")
    check(bool(pick) and pick["text"] == lede and pick["outlet"] == "The Daily",
          f"excerpt: the first qualifying FIRST sentence, verbatim, with its outlet ({pick and pick['outlet']})")
    check(ex.pick_attributed_excerpt(list(reversed(arts)), "Flood Forces Evacuation of River District") == pick,
          "excerpt: the choice does not depend on fetch order")
    for bad, why in (("Officials said it was notable that 40 homes flooded in the district overnight.", "kill list"),
                     ("Flooding hit the town.", "under 12 words"),
                     (" ".join(["Residents"] + ["waited"] * 30) + ".", "over 30 words"),
                     ("Floodwaters forced the evacuation of thousands of residents from the river district on", "not a sentence")):
        check(bool(ex.sentence_problems(bad)), f"excerpt refuses a planted sentence: {why}")
    none = ex.floor_payload([{"id": "z", "title": "t", "source_name": "X", "full_text": "Too short."}], "t")
    check(none == {"summary": "", "summary_tier": "rule_based", "summary_kind": "headline_only",
                   "excerpt_outlet": None},
          "excerpt: no qualifying sentence means headline and sources only")
    check(ex.first_sentence("The U.S. Senate voted 52 to 48 on Tuesday to confirm the nominee "
                            "after a long debate. Then it adjourned.")
          .endswith("after a long debate."), "excerpt: an abbreviation does not end the sentence")

    # Export normalization: legacy rule-based prose (no kind) is never served.
    legacy = {"summary_tier": "rule_based", "summary": "A sentence lifted from a source."}
    ex.normalize_card(legacy)
    check(legacy["summary"] == "" and legacy["summary_kind"] == "headline_only",
          "normalize: legacy rule-based prose becomes headline only")
    stale = {"summary_tier": "flash", "summary": "Void's.", "summary_kind": "excerpt", "excerpt_outlet": "AP"}
    ex.normalize_card(stale)
    check("summary_kind" not in stale and "excerpt_outlet" not in stale,
          "normalize: a written card loses a stale excerpt marking")
    unattributed = {"summary_tier": "rule_based", "summary": lede, "summary_kind": "excerpt", "excerpt_outlet": ""}
    check(bool(ex.card_problems(unattributed)), "normalize: an excerpt with no outlet is a breach")

    # The order: one stable partition, values re-dealt, sentinel untouched.
    rows = [{"id": "w1", "rank_world": 90.0, "summary_tier": "flash"},
            {"id": "r1", "rank_world": 80.0, "summary_tier": "rule_based"},
            {"id": "w2", "rank_world": 70.0, "summary_tier": "flash-lite"},
            {"id": "r2", "rank_world": 60.0, "summary_tier": "rule_based"},
            {"id": "w3", "rank_world": 50.0, "summary_tier": "flash"},
            {"id": "dup", "rank_world": -1.0, "summary_tier": "flash"}]
    check([r["id"] for r in written_first(rows)] == ["w1", "w2", "w3", "dup", "r1", "r2"],
          "order: written_first is a stable partition")
    moves = written_first_ranks(rows)
    check(moves == {"w2": 80.0, "w3": 70.0, "r1": 60.0, "r2": 50.0},
          f"order: rank values re-dealt so every written card ranks first ({moves})")
    check(is_displayable({"source_count": 4, "title": "t", "summary": "",
                          "summary_tier": "rule_based", "summary_kind": "headline_only"}),
          "display window: a headline-only rule-based card is still a card")
    return ok


def main() -> int:
    ok = planted_after_cut()
    ok = planted_excerpt() and ok
    tmp = Path(tempfile.mkdtemp(prefix="void-editorial-"))
    try:
        db = tmp / "state.db"
        stats = build(db)
        print(f"built harness DB: {stats['clusters']} clusters "
              f"(+{stats.get('non_candidates', 0)} non-candidate tail), "
              f"{stats['articles']} articles, {stats['printed']} printed rows")
        if not stats.get("non_candidates"):
            print("FAIL: no non-candidate tail, so the 8d.5 lift path is uncovered")
            return 1

        env = {
            "VOID_SQLITE_PATH": str(db),
            "DISABLE_ANTHROPIC": "1",
            "VOID_EXPORT_BUILD_DIR": str(tmp / "build-data"),
            "VOID_EXPORT_PUBLIC_DIR": str(tmp / "public-data"),
        }
        env.pop("GEMINI_API_KEY", None)

        def membership() -> dict:
            conn = sqlite3.connect(db)
            conn.row_factory = sqlite3.Row
            out: dict = {}
            for r in conn.execute("SELECT cluster_id, article_id FROM cluster_articles"):
                out.setdefault(r["cluster_id"], set()).add(r["article_id"])
            conn.close()
            return out

        # CEO 2026-12-17, end to end: two bench cards lose their summary, so
        # with no model the floor (8d.6) must write them as attributed
        # excerpts (or headline only) and 8d.7 must rank them after every
        # written card. Taken from ranks 2 and 4 so the planted defect (a
        # rule-based card above written ones) is what the run has to undo.
        _conn = sqlite3.connect(db)
        _top = [r[0] for r in _conn.execute(
            "SELECT id FROM story_clusters c WHERE source_count >= 3 AND "
            "EXISTS (SELECT 1 FROM cluster_articles a WHERE a.cluster_id = c.id) "
            "ORDER BY CAST(rank_world AS REAL) DESC LIMIT 4")]
        planted_rb = [_top[1], _top[3]] if len(_top) >= 4 else []
        for _cid in planted_rb:
            _conn.execute("UPDATE story_clusters SET summary = NULL, summary_tier = NULL, "
                          "summary_article_hash = NULL WHERE id = ?", (_cid,))
        _conn.commit()
        _conn.close()

        before = membership()
        stage = run([sys.executable, "pipeline/main.py", "--editorial-only"], env)
        if stage.returncode != 0:
            print("FAIL: editorial stage exited non-zero")
            print(stage.stdout[-3000:])
            return 1
        out = stage.stdout

        # 1. The holistic re-rank actually writes. "0/N clusters re-ranked" is
        #    the exact string production printed every day for weeks.
        import re
        m = re.search(r"Done\. (\d+)/(\d+) clusters re-ranked", out)
        if not m:
            print("FAIL: no re-rank summary line in the run output")
            ok = False
        elif m.group(1) != m.group(2) or m.group(1) == "0":
            print(f"FAIL: re-rank wrote {m.group(1)} of {m.group(2)} rows")
            ok = False
        else:
            print(f"PASS: re-rank wrote all {m.group(1)} rows")
        if "NOT confirmed written" in out:
            print("FAIL: run reported unconfirmed re-rank writes")
            ok = False

        # 2. The printed edition is the configured size.
        m = re.search(r"Printed (\d+) stories", out)
        if not m:
            print("FAIL: no print-archive line in the run output")
            ok = False
        elif int(m.group(1)) != ARCHIVE_CAP:
            print(f"FAIL: printed {m.group(1)} stories, configured cap is {ARCHIVE_CAP}")
            ok = False
        else:
            print(f"PASS: printed exactly {ARCHIVE_CAP} stories")

        # 3. Phase 7 is off, so no cluster ships a source_count its links
        #    cannot support.
        if "[same-event-merge]" in out:
            print("FAIL: Phase 7 same-event merge ran")
            ok = False

        # 3b. Stage 2 ran as one sequence: a bench was chosen, the bench was
        #     validated, and the ordering was lifted clear of the non-candidates.
        m = re.search(r"Candidate bench: (\d+) of \d+ pooled", out)
        if not m:
            print("FAIL: no candidate bench line (step 8c.5 did not run)")
            ok = False
        else:
            bench_n = int(m.group(1))
            if bench_n < DISPLAYED:
                print(f"FAIL: bench of {bench_n} cannot fill {DISPLAYED} slots")
                ok = False
            else:
                print(f"PASS: bench of {bench_n} for {DISPLAYED} slots")
        if not re.search(r"Editorial: \d+/\d+ candidates clean", out):
            print("FAIL: no editorial pass-rate line (step 8d.3 did not run)")
            ok = False
        else:
            print("PASS: editorial validation reported a pass rate")
        # rev 86: the rigor counters (points checked, cached cards judged
        # against their stored index) are reported every run.
        m = re.search(r"Rigor: (\d+)/(\d+) points dropped .*?(\d+)/(\d+) cached cards",
                      out)
        if not m:
            print("FAIL: no rigor line (points and cached cards were not checked)")
            ok = False
        else:
            print(f"PASS: rigor reported ({m.group(0)[:120]})")
        if "Bench lifted" not in out:
            print("FAIL: the bench was not lifted clear of the non-candidates")
            ok = False
        else:
            print("PASS: bench lifted clear of the non-candidates")

        # The lift must be measured from the lowest GENUINE candidate, not from
        # a near-duplicate's negative sentinel. On 2026-09-09 it was not, and a
        # lift of 48.04 instead of 0.32 carried a cluster the guard had removed
        # to +47.04, above every non-candidate. This used to be judged by size
        # ("a lift over 40 is a leak"), which fired on main on 2026-12-06 for a
        # genuine 40.4: the gates had demoted a real candidate to 20.1 under a
        # non-candidate at 59.5, and no sentinel was in the bench. The stage
        # now prints the minimum it measured from, and the defect is exactly
        # that minimum being negative. The arithmetic itself is tested below
        # with a planted sentinel.
        m = re.search(r"Bench lifted ([\d.]+) points clear .*?lowest candidate (-?[\d.]+)", out)
        if not m:
            print("FAIL: the lift line does not name the candidate it was measured from")
            ok = False
        elif float(m.group(2)) < 0:
            print(f"FAIL: bench lift of {m.group(1)} was measured from {m.group(2)}, "
                  f"a near-dup sentinel")
            ok = False
        else:
            print(f"PASS: bench lift of {m.group(1)} is measured from a real candidate "
                  f"({m.group(2)})")

        # The 2026-09-09 case, planted: a removed near-dup at the sentinel
        # must not set the minimum, and must not be lifted.
        sys.path.insert(0, str(ROOT / "pipeline"))
        from editorial.stage2 import bench_lift
        from ranker.feed_ranker import NEAR_DUP_REMOVED_RANK
        bench = [{"id": "a", "rank_world": 46.36}, {"id": "b", "rank_world": 50.0},
                 {"id": "dup", "rank_world": NEAR_DUP_REMOVED_RANK, "_near_dup_removed": True}]
        lift, floor, low, genuine, removed = bench_lift(bench, [{"id": "x", "rank_world": 46.04}])
        planted_ok = (abs(lift - 0.68) < 1e-6 and low == 46.36
                      and [r["id"] for r in removed] == ["dup"]
                      and "dup" not in [r["id"] for r in genuine])
        if planted_ok:
            print("PASS: a planted near-dup sentinel neither sets the lift nor is lifted")
        else:
            print(f"FAIL: planted sentinel: lift={lift} low={low} "
                  f"removed={[r['id'] for r in removed]}")
            ok = False

        # 3c. The merge invariant: ONLY a merge survivor gains articles, and it
        #     gains exactly its donor's. A clean cluster that was in no merge
        #     must end the run with the membership it started with. This is the
        #     contamination the disabled Phase 7 pass shipped.
        merges = out.count("[merge] KEEP")
        after = membership()
        gained = {k for k, v in after.items() if v - before.get(k, set())}
        if len(gained) != merges:
            print(f"FAIL: {len(gained)} clusters gained articles but only "
                  f"{merges} merges were logged")
            ok = False
        elif merges:
            print(f"PASS: {merges} merge(s), and only the {merges} survivor(s) "
                  f"gained articles")
        else:
            print("PASS: no merges, no cluster gained a foreign article")

        export = run([sys.executable, "pipeline/export_static.py"], env)
        if export.returncode != 0:
            print("FAIL: static export exited non-zero")
            print(export.stdout[-2000:])
            return 1

        # The export reports the share of per-article rows that were never
        # measured on every run, and marks each of them unscored. This DB is
        # built from the committed 2026-09-20 snapshot, which the broken step
        # 6b wrote, so the share here is high on purpose: what is asserted is
        # that the line is printed, not that the number is low. The threshold
        # lives in tests/test_bias_defaults_gate.py, against the committed
        # export. VOID_BIAS_DEFAULTS_GATE=warn used to be set here because the
        # export refused such a run; it degrades now, so nothing needs the
        # escape hatch (2026-09-21).
        # rev 85, P1-4: Stage 2 writes the grounding index at 8f from whole
        # bodies, and the export keeps it instead of rebuilding it from what
        # step 10 leaves. Exercised end to end here, because the defect was an
        # ORDERING across two processes that no unit test of either could see.
        m = re.search(r"\[8f\] Grounding index: (\d+) bench record", out)
        if not m or int(m.group(1)) == 0:
            print("FAIL: Stage 2 wrote no grounding index at 8f")
            ok = False
        else:
            print(f"PASS: Stage 2 wrote {m.group(1)} grounding records at 8f")
        m = re.search(r"grounding/: (\d+) cluster files .*?; (\d+) kept", export.stdout)
        if not m or int(m.group(2)) == 0:
            print("FAIL: the export rebuilt every grounding record instead of "
                  "keeping Stage 2's")
            ok = False
        else:
            print(f"PASS: the export kept {m.group(2)} of {m.group(1)} "
                  f"pre-truncation grounding records")

        gate_line = next((ln for ln in export.stdout.splitlines()
                          if ln.startswith("bias defaults:")), "")
        if not gate_line:
            print("FAIL: the export did not report the bias defaults share")
            ok = False
        else:
            print(f"PASS: defaults gate ran ({gate_line})")

        feed = json.loads((tmp / "build-data" / "feed.json").read_text())["clusters"]
        amap = json.loads((tmp / "build-data" / "archiveMap.json").read_text())
        # "displayed" MUST mirror serverFeed exactly, and serverFeed drops ghost
        # clusters (a stale source_count still ranks a cluster in, but all its
        # cluster_articles links were cascade-dropped, so its Deep Dive is
        # empty). The print archive applies the same ghost guard via
        # `with_articles`, so without it here the test's window and the printed
        # window differ by exactly the ghosts: the harness's synthesized
        # non-candidate tail (real source counts, NO linked articles) can rerank
        # into the top ranks, and those cards are correctly absent from the
        # archive but a ghost-blind filter keeps them and demands a permalink
        # they should never have. `after` is the post-run membership (clusters
        # that still have >=1 article), which is exactly the ghost-guard set.
        with_articles = set(after)
        displayed = filter_displayable(feed, DISPLAYED, with_articles=with_articles)

        # 4. Enough stories to fill the page.
        if len(displayed) < DISPLAYED:
            print(f"FAIL: only {len(displayed)} displayable stories for {DISPLAYED} slots")
            ok = False
        else:
            print(f"PASS: {len(displayed)} displayable stories fill {DISPLAYED} slots")

        # 5. THE tail-URL regression: every displayed card resolves to a
        #    /story/<uuid>/ permalink, so serverFeed never falls back.
        missing = [c["title"][:50] for c in displayed if c["id"] not in amap]
        if missing:
            print(f"FAIL: {len(missing)} displayed cards have no permalink: {missing[:3]}")
            ok = False
        else:
            print(f"PASS: all {len(displayed)} displayed cards have a /story/ permalink")

        # 6. Every emitted permalink is the canonical shape.
        bad = [v for v in amap.values() if not re.match(r"^/story/[0-9a-f-]{36}/$", v)]
        if bad:
            print(f"FAIL: malformed permalinks: {bad[:3]}")
            ok = False
        else:
            print("PASS: every permalink is /story/<uuid>/")

        # 6b. Displayed is a subset of what Stage 2 examined. This is the
        #     invariant the whole restructure exists for: no card reaches the
        #     page without having been summarized, critiqued and validated.
        # The bench is not printed id by id, so assert the checkable form:
        # every displayed card carries a summary tier, and only the Stage 2
        # passes write one.
        untiered = [c["title"][:40] for c in displayed if not (c.get("summary_tier") or "").strip()]
        if untiered:
            print(f"FAIL: {len(untiered)} displayed cards were never summarized: {untiered[:3]}")
            ok = False
        else:
            print(f"PASS: all {len(displayed)} displayed cards carry a summary tier")

        # 6c. CEO 2026-12-17: the planted rule-based cards were written as
        #     attributed excerpts (or headline only) and rank after every
        #     written card; the pre-commit gate agrees.
        from test_feed_buildable import excerpt_problems
        if "[8d.7] Written cards first" not in out:
            print("FAIL: step 8d.7 (written cards first) did not run")
            ok = False
        by_id = {c["id"]: c for c in feed}
        planted = [by_id.get(cid) for cid in planted_rb]
        kinds = [(c or {}).get("summary_kind") for c in planted]
        if not planted_rb or any(c is None for c in planted) or any(
                (c.get("summary_tier") or "") != "rule_based" for c in planted):
            print(f"FAIL: the planted cards did not come back rule-based ({kinds})")
            ok = False
        elif not all(k in ("excerpt", "headline_only") for k in kinds):
            print(f"FAIL: a rule-based card shipped as Void's summary ({kinds})")
            ok = False
        else:
            print(f"PASS: the floor wrote the planted cards as {kinds}"
                  + "".join(f"; From {c['excerpt_outlet']}: {c['summary'][:60]!r}"
                            for c in planted if c.get("summary_kind") == "excerpt"))
        probs = excerpt_problems(feed, DISPLAYED)
        if probs:
            print(f"FAIL: rule-based order or shape in the export: {probs[:3]}")
            ok = False
        else:
            print("PASS: no rule-based card ranks above a written card in the twenty")
        # Over the bench itself (the export's rows above the first non-candidate
        # cannot be told apart here, so the planted pair is judged directly):
        # every written card the run examined sits above both planted cards.
        pos = {c["id"]: i for i, c in enumerate(feed)}
        rb_pos = [pos[c] for c in planted_rb if c in pos]
        written_after = [c["title"][:40] for c in feed
                         if (c.get("summary_tier") or "") not in ("", "rule_based")
                         and rb_pos and pos[c["id"]] > min(rb_pos)
                         and c["id"] in after]
        if written_after:
            print(f"FAIL: written cards rank below a planted rule-based card: {written_after[:3]}")
            ok = False

        # 7. The export carries the fields the offline replay harness needs.
        for field in ("content_type", "disaster_severity"):
            if field not in feed[0]:
                print(f"FAIL: feed.json is missing {field}, the replay harness needs it")
                ok = False
        else:
            print("PASS: feed.json carries content_type and disaster_severity")

        # 8. rev 86 WS-G: Stage 2 records its counters for validation/rigor.py
        # in the run's own build dir, and the post-export audit reads the
        # export it just made. Across two processes again, so end to end here.
        run_file = tmp / "build-data" / "rigor-run.json"
        counters = json.loads(run_file.read_text()) if run_file.exists() else {}
        s2 = counters.get("stage2") or {}
        if not counters.get("startedAt") or "fresh_ids" not in s2 \
                or "critique_unread" not in s2 or "cuts_by_reason" not in s2:
            print(f"FAIL: Stage 2 recorded no rigor counters ({sorted(s2)})")
            ok = False
        else:
            print(f"PASS: Stage 2 recorded rigor counters ({s2.get('candidates')} candidates, "
                  f"{s2.get('critique_unread')} unread by the critique, "
                  f"{s2.get('cut_sentences')} sentence(s) cut)")
        # Only that it RAN is asserted. The harness rebuilds articles from the
        # deepdive files, which keep each source's 300-character snippet, and
        # its cards are the committed ones, written in production from whole
        # bodies, so its findings say nothing about the cards.
        audit = run([sys.executable, "scripts/audit_grounding.py", "--quiet",
                     "--build-data", str(tmp / "build-data")], env)
        if "F-1:" not in audit.stdout or "F-2:" not in audit.stdout \
                or "Traceback" in audit.stderr:
            print("FAIL: the grounding audit did not run over the export")
            print(audit.stdout[-1500:] + audit.stderr[-1500:])
            ok = False
        else:
            print("PASS: the grounding audit read the export (findings not judged: "
                  "harness bodies are deepdive snippets)")

        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
