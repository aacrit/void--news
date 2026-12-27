#!/usr/bin/env python3
"""Rule 1, cut and publish: the export cuts what the gate would confirm.

CEO 2026-10-04, after run #389 held the whole edition back for two wrong
lines (a date the card's own points contradicted, and an "18,000 feet" no
source carries). pipeline/editorial/cut_confirmed.py runs at the end of the
export, before the gate. Planted here, against the real grounding index:

  - a summary sentence with a number no source carries is cut from feed.json,
    the latest archive row and both database tables; the other sentences are
    kept word for word and nothing is written in the cut line's place;
  - a point with a number no source carries is cut from every copy;
  - after the cuts, the gate's own audit confirms nothing (F-1 passes);
  - a card whose HEAD carries the finding cannot be fixed by a cut, and a
    card is never pulled from the feed (that would move an unprinted story,
    with no /story/ page, into the twenty): it is left as it is, reported, and
    the gate still holds the edition, as before;
  - a "cannot confirm" card (a stub record) is never cut: absence of evidence
    is not evidence of absence;
  - a clean card is untouched;
  - cuts.json records each cut, and holds no publisher prose.

    python3 tests/test_cut_confirmed.py
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline.editorial import cut_confirmed  # noqa: E402
from pipeline.editorial import grounding as G  # noqa: E402
from pipeline.validation import rigor  # noqa: E402
from pipeline.utils import archive_store  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'ok' if cond else 'FAIL'}] {name}" + (f": {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


SOURCE = ("Officials said 312 people were evacuated from the valley on Tuesday. "
          "The governor said the state would rebuild every home that was lost. "
          "Rescue teams from Operation Safe Harbor moved 312 people by evening. "
          "The river crested at 9 metres before dawn.")
GOOD_1 = "Officials said 312 people were evacuated from the valley on Tuesday."
GOOD_2 = "The river crested at 9 metres before dawn."
BAD = "The flood destroyed 4,700 homes across the region."
POINT_OK = "Outlets agree that 312 people were evacuated."
POINT_BAD = "Some sources report the river crested at 14 metres."


def article(cid: str, i: int, text: str = SOURCE) -> dict:
    return {"id": f"{cid}-a{i}", "url": f"https://example.org/{cid}/{i}",
            "title": "Valley evacuated", "summary": "", "full_text": text}


def card(cid: str, summary: str, title="Valley Evacuated After Floods",
         cons=None, div=None) -> dict:
    return {"id": cid, "title": title, "summary": summary, "summary_tier": "flash",
            "source_count": 5, "consensus_points": list(cons or []),
            "divergence_points": list(div or [])}


BAD_CARD = "c-bad"
HEAD_CARD = "c-head"
STUB_CARD = "c-stub"
CLEAN_CARD = "c-clean"
BUILT = "2026-10-04T16:42:33Z"


def build_tree(with_head: bool = True) -> tuple[pathlib.Path, str]:
    d = pathlib.Path(tempfile.mkdtemp(prefix="cut-"))
    (d / G.DIRNAME).mkdir()
    cards = [
        card(BAD_CARD, f"{GOOD_1} {BAD} {GOOD_2}", cons=[POINT_OK], div=[POINT_BAD]),
        card(HEAD_CARD, f"{GOOD_1} {GOOD_2}", title="Flood Destroys 4,700 Homes"),
        card(STUB_CARD, f"{GOOD_1} {BAD}"),
        card(CLEAN_CARD, f"{GOOD_1} {GOOD_2}", cons=[POINT_OK]),
    ]
    if not with_head:
        cards = [c for c in cards if c["id"] != HEAD_CARD]
    (d / "feed.json").write_text(json.dumps({"clusters": cards, "builtAt": BUILT}))
    for cid in (BAD_CARD, HEAD_CARD, STUB_CARD, CLEAN_CARD):
        rec = G.build_record(cid, [article(cid, i) for i in range(3)], stage=G.STAGE_PRE)
        if cid == STUB_CARD:
            for a in rec["articles"]:
                a["stub"] = True
        (d / G.DIRNAME / f"{cid}.json").write_text(json.dumps(rec))
    run = {"startedAt": "2026-10-04T15:00:00Z",
           "stage2": {"fresh_ids": [BAD_CARD, HEAD_CARD, CLEAN_CARD]}}
    (d / rigor.RUN_NAME).write_text(json.dumps(run))
    archive = [dict(c, source_cluster_id=c["id"], printed_on="2026-10-04") for c in cards]
    archive.append(dict(card(BAD_CARD, f"{GOOD_1} {BAD}"), source_cluster_id=BAD_CARD,
                        printed_on="2026-10-03"))
    archive_store.write_archive(d, archive)

    db = str(d / "state.db")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE story_clusters (id TEXT, title TEXT, summary TEXT, "
                "consensus_points TEXT, divergence_points TEXT)")
    con.execute("CREATE TABLE printed_stories (id TEXT, source_cluster_id TEXT, printed_on TEXT, "
                "title TEXT, summary TEXT, consensus_points TEXT, divergence_points TEXT)")
    for c in cards:
        con.execute("INSERT INTO story_clusters VALUES (?,?,?,?,?)",
                    [c["id"], c["title"], c["summary"], json.dumps(c["consensus_points"]),
                     json.dumps(c["divergence_points"])])
        con.execute("INSERT INTO printed_stories VALUES (?,?,?,?,?,?,?)",
                    [f"p-{c['id']}", c["id"], "2026-10-04", c["title"], c["summary"],
                     json.dumps(c["consensus_points"]), json.dumps(c["divergence_points"])])
    con.commit()
    con.close()
    return d, db


def card_gate_checks() -> None:
    """The card gate (2026-11-20): the export cut reached the cards only, after
    the TL;DR and On Air were written from the uncut cards. On 2026-11-19 the
    card lost "the 2020 Brexit settlement" and the TL;DR printed it and On Air
    spoke it; on 2026-11-20 the same happened to "47 to 60 miles"."""
    import os
    from pipeline.editorial import derived_grounding as dg
    from pipeline.briefing import daily_brief_generator as dbg

    d, _ = build_tree(with_head=False)
    feed = json.loads((d / "feed.json").read_text())["clusters"]
    # Routing reads the names a sentence shares with one story alone, so the
    # story under test gets a name no other fixture card carries. A sentence
    # that names no story is routed nowhere and judged by no gate.
    bad = dict(next(c for c in feed if c["id"] == BAD_CARD), title="Kestrel Valley Floods")
    stub = next(c for c in feed if c["id"] == STUB_CARD)
    feed = [bad if c["id"] == BAD_CARD else c for c in feed]
    named_bad = "The flood in Kestrel Valley destroyed 4,700 homes across the region."
    gates = cut_confirmed.card_gates(feed, build=d)
    check("a gate for each story whose index can confirm an absence, none for a stub",
          BAD_CARD in gates and CLEAN_CARD in gates and STUB_CARD not in gates, str(sorted(gates)))

    # Without the gate, the TL;DR keeps what the card will lose: the uncut card
    # carries 4,700, so the story's text "supports" it. That was the failure.
    dg.clear_card_gates()
    bad = dict(bad, summary=f"{GOOD_1} {named_bad} {GOOD_2}")
    feed = [bad if c["id"] == BAD_CARD else c for c in feed]
    tldr = f"Kestrel Valley officials moved families overnight. {named_bad}"
    kept, _ = dg.ground_brief(tldr, [bad])
    check("(the failure) without the gate the TL;DR keeps the card's wrong line", named_bad in kept, kept)
    dg.set_card_gates(gates, feed)
    try:
        kept, cuts = dg.ground_brief(tldr, [bad])
        check("with the gate the TL;DR loses the line the card gate confirms wrong",
              named_bad not in kept and "moved families" in kept
              and any("card gate" in c.reason for c in cuts), kept)

        # On Air spells years; the gate reads them as years.
        line = "The valley last flooded in two thousand nineteen, officials said."
        kept, _ = dg.ground_text(line, dg.Evidence(bad))
        check("a spoken year no source carries is cut from a script line", not kept.strip(), kept)
        check("a spoken count is never read as a year",
              dg.spoken_years("twenty one people") == "twenty one people"
              and dg.spoken_years("the twenty seventeen campaign") == "the 2017 campaign")

        # A whole-day line (the union) is asked of the story it names.
        union = dg.Evidence("\n".join(dg.cluster_text(c) for c in feed))
        kept, _ = dg.ground_text(named_bad, union)
        check("a whole-day sentence is asked of the story it names", not kept.strip(), kept)
        kept, cuts = dg.ground_text(BAD, union)
        check("a whole-day sentence that names no story is judged by no gate",
              not any("card gate" in c.reason for c in cuts), str(cuts))

        # A story with no gate borrows none (2026-11-19: the ICJ sentence's
        # "2017", in 16 of its sources, was judged by another story's index).
        kept, cuts = dg.ground_text(f"{GOOD_1} {BAD}", dg.Evidence(stub))
        check("a story with no gate is judged by no other story's gate",
              not any("card gate" in c.reason for c in cuts), str(cuts))
    finally:
        dg.clear_card_gates()

    # A misattachment is never cut by the card gate (A3, 2026-12-25). It used
    # to cut a number the card lost; replayed, the verdict fired on TRUE lines
    # ("ages 9 and 10" beside Bedford Avenue, the Senate's 71 to 27), because
    # the index cannot tell a name spelled another way from a rival. Planted
    # with the real audit: "Operation Safe Harbor" is the source's name for
    # 312, so "Operation Lifeline" beside 312 is what the old rule cut.
    moved = "Crews from Operation Lifeline moved 312 people by evening."
    lost_card = dict(bad, summary=f"{GOOD_1} {moved}")
    v = G.Verifier(G.build_record(BAD_CARD, [article(BAD_CARD, i) for i in range(3)],
                                  stage=G.STAGE_PRE))
    found = rigor.audit_text("", moved, v, where="card", state=rigor.CONFIRMABLE)
    check("the index suspects the misattachment and says it cannot confirm it",
          [(f["kind"], f["status"]) for f in found] == [("misattached", "cannot confirm")],
          str(found))
    g = cut_confirmed.card_gates([lost_card], build=d)[BAD_CARD]
    check("the card gate never cuts a misattachment from the TL;DR", g(moved) is None)
    check("the card gate still cuts a number in no source",
          bool(g("Strikes destroyed 4,700 homes across the region.")))

    # The brief: TL;DR headline grounded, the Opinion's title spoken.
    os.environ["VOID_EXPORT_BUILD_DIR"] = str(d)
    try:
        clean = next(c for c in feed if c["id"] == CLEAN_CARD)
        head = "Valley Evacuated After Floods"
        br = {"tldr_text": f"{GOOD_1}", "tldr_headline": "Flood Of Two Thousand Nineteen Returns",
              "opinion_text": f"{GOOD_1} {GOOD_2}", "opinion_headline": head,
              "opinion_audio_script": f"{head}. {GOOD_1}",
              "_opinion_cluster_ref": clean, "_fresh_opinion": True}
        cuts = dbg._ground_brief_result(br, [clean], "test")
        check("a TL;DR headline that fails falls back to the lead card's title",
              br["tldr_headline"] == clean["title"], str(br["tldr_headline"]))
        check("the Opinion's spoken title survives its own grounding (title case is not a name)",
              br["opinion_audio_script"].startswith(head), br["opinion_audio_script"][:80])
    finally:
        os.environ.pop("VOID_EXPORT_BUILD_DIR", None)
        dg.clear_card_gates()


def context_checks() -> None:
    """A sentence suspected only in its card's context is reported, not cut.

    2026-12-13, both runs: the gate read headline and summary together and
    confirmed one misattached number per day on a summary sentence whose name
    came from the headline. Since A3 (2026-12-25) a misattachment against the
    committed index is "cannot confirm": reported, never cut, never a hold.
    Planted: "the operation" resolves only to the head's name.
    """
    d, _db = build_tree(with_head=False)
    cid = "c-ctx"
    ctx = "Crews from the operation moved 312 people by evening."
    c = card(cid, f"{GOOD_1} {ctx} {GOOD_2}", title="Operation Lifeline clears the valley")
    rec = G.build_record(cid, [article(cid, i) for i in range(3)], stage=G.STAGE_PRE)
    (d / G.DIRNAME / f"{cid}.json").write_text(json.dumps(rec))
    found = rigor.audit_cluster(c, d, True)["findings"]
    check("the gate suspects the summary sentence in its card's context, and cannot confirm it",
          [(f["kind"], f["status"]) for f in found] == [("misattached", "cannot confirm")]
          and found[0]["message"].startswith("summary "), str(found))
    check("nothing is cut and nothing holds the edition",
          cut_confirmed.plan_card(c, d, True) is None)
    head = card(cid, f"{GOOD_1} {GOOD_2}", title="Flood Destroys 4,700 Homes")
    hp = cut_confirmed.plan_card(head, d, True)
    check("a headline finding is still never cut", hp is not None and not hp["sentences"] and hp["left"],
          str(hp))


def lede_checks() -> None:
    """E-20 after the cut (2026-12-16). The cut removed sentence 1 and left a
    lede pointing back at it: "However, the broadcaster declined ..." on the
    BBC card, "The incident follows statements from ..." under an Iran tanker
    strike. Planted: the cut sentence is the lede, and what follows it opens on
    "The incident". Consensus point 1 names the headline's subject and is
    moved up, on every copy alike; a point that does not name it moves
    nothing."""
    d, db = build_tree(with_head=False)
    orphan = "The incident follows days of rain in the hills."
    point = "Officials evacuated 312 people from the flooded valley."
    off = "The river crested before dawn."
    lede_card = card("c-lede", f"{BAD} {orphan} {GOOD_1}", cons=[point])
    twin_card = card("c-twin", f"{BAD} {orphan} {GOOD_1}", cons=[off])
    feed = json.loads((d / "feed.json").read_text())
    feed["clusters"] += [lede_card, twin_card]
    (d / "feed.json").write_text(json.dumps(feed))
    run = json.loads((d / rigor.RUN_NAME).read_text())
    run["stage2"]["fresh_ids"] += ["c-lede", "c-twin"]
    (d / rigor.RUN_NAME).write_text(json.dumps(run))
    arch = archive_store.load_archive(d)
    arch += [dict(c, source_cluster_id=c["id"], printed_on="2026-10-04") for c in (lede_card, twin_card)]
    archive_store.write_archive(d, arch)
    con = sqlite3.connect(db)
    for c in (lede_card, twin_card):
        rec = G.build_record(c["id"], [article(c["id"], i) for i in range(3)], stage=G.STAGE_PRE)
        (d / G.DIRNAME / f"{c['id']}.json").write_text(json.dumps(rec))
        con.execute("INSERT INTO story_clusters VALUES (?,?,?,?,?)",
                    [c["id"], c["title"], c["summary"], json.dumps(c["consensus_points"]), "[]"])
        con.execute("INSERT INTO printed_stories VALUES (?,?,?,?,?,?,?)",
                    [f"p-{c['id']}", c["id"], "2026-10-04", c["title"], c["summary"],
                     json.dumps(c["consensus_points"]), "[]"])
    con.commit()
    con.close()

    cut_confirmed.run(d, db)
    want = f"{point} {orphan} {GOOD_1}"
    by = {c["id"]: c for c in json.loads((d / "feed.json").read_text())["clusters"]}
    check("E-20: a lede the cut orphans takes consensus point 1 in the feed",
          by["c-lede"]["summary"] == want, by["c-lede"]["summary"])
    today = {r["source_cluster_id"]: r for r in archive_store.load_archive(d)
             if r["printed_on"] == "2026-10-04"}
    con = sqlite3.connect(db)
    sc = con.execute("SELECT summary FROM story_clusters WHERE id='c-lede'").fetchone()[0]
    ps = con.execute("SELECT summary FROM printed_stories WHERE source_cluster_id='c-lede'").fetchone()[0]
    twin_sc = con.execute("SELECT summary FROM story_clusters WHERE id='c-twin'").fetchone()[0]
    con.close()
    check("E-20: the archive row and both state rows carry the same repaired text",
          today["c-lede"]["summary"] == want and sc == want and ps == want, f"{sc!r} / {ps!r}")
    check("E-20: a point that does not name the headline's subject moves nothing (the cut alone)",
          by["c-twin"]["summary"] == f"{orphan} {GOOD_1}" and twin_sc == f"{orphan} {GOOD_1}",
          by["c-twin"]["summary"])
    rec = {c["id"]: c for c in json.loads((d / cut_confirmed.CUTS_NAME).read_text())["cards"]}
    check("E-20: cuts.json records the lede moved up", rec.get("c-lede", {}).get("lede") == point
          and rec.get("c-twin", {}).get("lede") is None, json.dumps(rec.get("c-lede"))[:200])
    audit = rigor.audit_feed(json.loads((d / "feed.json").read_text()), d,
                             rigor.fresh_ids(rigor.run_counters(d, BUILT)))
    left = [(c["id"], f["message"]) for c in audit["cards"]
            for f in c["findings"] if f["status"] == "confirmed"]
    check("E-20: after the repair the gate confirms nothing", not left, str(left))


def main() -> int:
    d, db = build_tree()
    clean_before = next(c for c in json.loads((d / "feed.json").read_text())["clusters"]
                        if c["id"] == CLEAN_CARD)

    # The gate fails the planted tree before the cut.
    feed0 = json.loads((d / "feed.json").read_text())
    audit0 = rigor.audit_feed(feed0, d, rigor.fresh_ids(rigor.run_counters(d, BUILT)))
    confirmed0 = [c["id"] for c in audit0["cards"]
                  if any(f["status"] == "confirmed" for f in c["findings"])]
    check("the planted tree fails the gate before the cut",
          set(confirmed0) == {BAD_CARD, HEAD_CARD}, str(confirmed0))

    done = cut_confirmed.run(d, db)

    feed = json.loads((d / "feed.json").read_text())
    by = {c["id"]: c for c in feed["clusters"]}
    bad = by.get(BAD_CARD)
    check("a wrong summary sentence is cut from the feed",
          bad is not None and BAD not in bad["summary"], bad and bad["summary"])
    check("the card's other sentences are kept word for word, nothing written in",
          bad is not None and bad["summary"] == f"{GOOD_1} {GOOD_2}", bad and bad["summary"])
    check("a wrong point is cut", bad is not None and POINT_BAD not in bad["divergence_points"]
          and bad["consensus_points"] == [POINT_OK], bad and json.dumps(bad))
    check("a card whose head is wrong is left in place, never pulled from the feed",
          by.get(HEAD_CARD, {}).get("title") == "Flood Destroys 4,700 Homes"
          and [c["id"] for c in feed["clusters"]] == [BAD_CARD, HEAD_CARD, STUB_CARD, CLEAN_CARD]
          and done.get("left") == 1, str(done))
    check("a cannot-confirm card is never cut",
          by.get(STUB_CARD, {}).get("summary") == f"{GOOD_1} {BAD}", json.dumps(by.get(STUB_CARD)))
    check("a clean card is untouched", by.get(CLEAN_CARD) == clean_before)

    arch = archive_store.load_archive(d)
    today = {r["source_cluster_id"]: r for r in arch if r["printed_on"] == "2026-10-04"}
    check("the latest archive row is cut the same way",
          today.get(BAD_CARD, {}).get("summary") == f"{GOOD_1} {GOOD_2}"
          and POINT_BAD not in today.get(BAD_CARD, {}).get("divergence_points", []))
    check("the head card's archive row is left as it was", HEAD_CARD in today)
    older = [r for r in arch if r["printed_on"] == "2026-10-03"]
    check("an earlier day's archive row is left as printed (a correction's job, not this)",
          older and BAD in older[0]["summary"])

    con = sqlite3.connect(db)
    sc = dict(con.execute("SELECT id, summary FROM story_clusters").fetchall())
    ps = dict(con.execute("SELECT id, summary FROM story_clusters").fetchall())
    pts = con.execute("SELECT divergence_points FROM story_clusters WHERE id=?", [BAD_CARD]).fetchone()[0]
    printed = [r[0] for r in con.execute("SELECT source_cluster_id FROM printed_stories")]
    printed_bad = con.execute("SELECT summary FROM printed_stories WHERE source_cluster_id=?",
                              [BAD_CARD]).fetchone()[0]
    con.close()
    check("the state database is cut, so the next export cannot put it back",
          sc[BAD_CARD] == f"{GOOD_1} {GOOD_2}" and printed_bad == f"{GOOD_1} {GOOD_2}"
          and POINT_BAD not in json.loads(pts), f"{sc[BAD_CARD]!r} / {printed_bad!r}")
    check("no printed row is deleted", sorted(printed) == sorted([BAD_CARD, HEAD_CARD, STUB_CARD, CLEAN_CARD])
          and HEAD_CARD in ps)

    audit = rigor.audit_feed(feed, d, rigor.fresh_ids(rigor.run_counters(d, BUILT)))
    left = [(c["id"], f["message"]) for c in audit["cards"]
            for f in c["findings"] if f["status"] == "confirmed"]
    check("what a cut cannot fix still fails the gate (the edition is held, as before)",
          left and all(cid == HEAD_CARD for cid, _ in left), str(left))

    d2, db2 = build_tree(with_head=False)
    cut_confirmed.run(d2, db2)
    feed2 = json.loads((d2 / "feed.json").read_text())
    audit2 = rigor.audit_feed(feed2, d2, rigor.fresh_ids(rigor.run_counters(d2, BUILT)))
    left2 = [(c["id"], f["message"]) for c in audit2["cards"]
             for f in c["findings"] if f["status"] == "confirmed"]
    check("with only cuttable errors, after the cut the gate confirms nothing (F-1 passes)",
          not left2, str(left2))

    cuts = json.loads((d / cut_confirmed.CUTS_NAME).read_text())
    rec = {c["id"]: c for c in cuts["cards"]}
    check("cuts.json records each cut, and what could not be cut",
          rec.get(BAD_CARD, {}).get("sentences", [{}])[0].get("text") == BAD
          and rec.get(BAD_CARD, {}).get("points", [{}])[0].get("text") == POINT_BAD
          and bool(rec.get(HEAD_CARD, {}).get("left")), json.dumps(cuts)[:300])
    check("cuts.json carries no publisher prose (only the card's own lines)",
          SOURCE not in json.dumps(cuts))

    # 2026-12-16: the archive is written in the exporter's own format.
    # cut_confirmed wrote indent=2, so every edition with a cut flipped the
    # whole archive.json (61.5 MB indented, 49.7 MB compact) toward GitHub's
    # 100 MB per-file limit. export_static.wj is json.dump(ensure_ascii=False).
    # The archive is monthly shards now (2026-12-27): each one, and the index.
    shard_texts = [f.read_text(encoding="utf-8")
                   for f in sorted(archive_store.shard_dir(d).iterdir()) if f.is_file()]
    check("the archive is rewritten compact, byte for byte the exporter's format",
          len(shard_texts) >= 2 and all(
              t == json.dumps(json.loads(t), ensure_ascii=False) and "\n" not in t
              for t in shard_texts), str([t[:40] for t in shard_texts]))
    check("the cut leaves the archive as monthly shards, with no archive.json beside them",
          not (d / "archive.json").exists()
          and (archive_store.shard_dir(d) / "2026-10.json").is_file()
          and len(archive_store.load_archive(d)) == len(arch))
    check("the feed is rewritten in the exporter's format too",
          "\n" not in (d / "feed.json").read_text(encoding="utf-8"))

    # 2026-12-16: a run with nothing to cut still writes cuts.json for its own
    # build. In 7 of 31 editions the file kept the previous run's builtAt and
    # cards, so a zero-cut day could not be told from a stage that never ran.
    d3, db3 = build_tree(with_head=False)
    feed3 = json.loads((d3 / "feed.json").read_text())
    feed3["clusters"] = [c for c in feed3["clusters"] if c["id"] == CLEAN_CARD]
    (d3 / "feed.json").write_text(json.dumps(feed3))
    (d3 / cut_confirmed.CUTS_NAME).write_text(json.dumps(
        {"builtAt": "2026-10-03T12:00:00Z", "cards": [{"id": "yesterday", "title": "Old"}]}))
    def _shards(t):
        return {f.name: f.read_text() for f in archive_store.shard_dir(t).iterdir()}
    arch3_before = _shards(d3)
    done3 = cut_confirmed.run(d3, db3)
    cuts3 = json.loads((d3 / cut_confirmed.CUTS_NAME).read_text())
    check("a zero-cut run writes cuts.json for its own build, with no cards",
          cuts3.get("builtAt") == BUILT and cuts3.get("cards") == []
          and not done3.get("sentences"), json.dumps(cuts3)[:200])
    check("a zero-cut run leaves the archive untouched",
          _shards(d3) == arch3_before)

    # Idempotent: a second pass over the cut tree changes nothing.
    before = (d / "feed.json").read_text()
    again = cut_confirmed.run(d, db)
    check("a second pass cuts nothing", (d / "feed.json").read_text() == before
          and not again.get("sentences") and not again.get("points"), str(again))

    # A summary with paragraph breaks keeps them.
    check("a paragraph break survives a cut",
          cut_confirmed.remove_sentence(f"{GOOD_1}\n\n{BAD} {GOOD_2}", BAD) == f"{GOOD_1}\n\n{GOOD_2}")

    card_gate_checks()
    context_checks()
    lede_checks()

    if failures:
        print(f"\n{len(failures)} check(s) failed")
        return 1
    print("\nPASS  rule 1 cut and publish: wrong lines cut from every copy, the rest ships, the gate passes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
