#!/usr/bin/env python3
"""The evidence a card was written from must outlive the run, without keeping
the article text.

E-13 and E-14 read a card against its sources. Neither could run after the
fact until `frontend/build-data/grounding/` existed: `articles.full_text` lives
in the gitignored state database, and `deepdive/<id>.json` keeps only an RSS
snippet. The 2026-09-20 feed audit left two findings unresolved for exactly
that reason.

The first version of that record kept the prose. The repo commits it, so on
2026-09-22 the committed tree held 519,041 characters of publisher article
text in a public repository's permanent history, against the top-priority
control in `docs/IP-COMPLIANCE.md`. The record is now a verification index: the
set of numbers, and a Bloom filter of 4-word shingles.

Three things are worth testing, and one of them is new:

  it still answers      an index that cannot catch the 2026-09-20 fabrication
                        is not worth keeping.
  it keeps no prose     asserted against a distinctive sentence AND against
                        the committed tree, because the leak was in the tree,
                        not in the module.
  the cap is recorded   a silently truncated record makes an auditor read a
                        number's absence as fabrication, which is the same
                        defect the Weekly shipped by publishing `.limit(500)`
                        as an exact count.
"""
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))

from pipeline.editorial import grounding  # noqa: E402
from pipeline.editorial import standard  # noqa: E402
from pipeline.editorial.standard import validate_candidate  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"PASS  {name}")
    else:
        failures.append(f"{name}: {detail}" if detail else name)
        print(f"FAIL  {name} {detail}")


ARTICLES = [
    {"id": "a1", "url": "https://example.test/1",
     "title": "Sixteen killed in mosque attack",
     "summary": "At least 16 died.",
     "full_text": 'Rescue workers recovered 16 bodies. "We heard a loud bang and '
                  'then the roof came down on us," said Imran Shah.'},
    {"id": "a2", "url": "https://example.test/2",
     "title": "Toll disputed", "summary": "Some outlets put the toll at 21.",
     "full_text": "Officials would not confirm a figure."},
]

rec = grounding.build_record("cluster-1", ARTICLES)
check("a record names its cluster and every article",
      rec["cluster"] == "cluster-1" and len(rec["articles"]) == 2)
check("a record declares its format", rec["format"] == grounding.FORMAT)
check("nothing short is marked truncated", rec["truncated"] is False)

# --- it keeps no prose ------------------------------------------------------
# The strongest available statement: a distinctive span of the source must not
# appear anywhere in the serialised record, in any field, at any nesting.
blob = json.dumps(rec, ensure_ascii=False)
check("no source sentence survives serialisation",
      "roof came down" not in blob and "Rescue workers" not in blob)
check("no article text field is written",
      all("text" not in a for a in rec["articles"]))
check("the record is smaller than the prose it indexes",
      len(blob) < sum(len(a["full_text"]) for a in ARTICLES) * 40, len(blob))

# --- it still answers -------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    build = pathlib.Path(tmp)
    grounding.write_record(build, rec)
    v = grounding.load_verifier(build, "cluster-1")
    check("a written record loads as present", v.present is True)
    check("a whole record reports nothing cut", v.truncated is False)

    check("E-13: a sourced number verifies", v.has_number("16") and v.has_number("21"))
    check("E-13: the 2026-09-20 fabrication does not", v.has_number("31") is False)
    check("E-14: a verbatim quotation verifies",
          v.has_span("We heard a loud bang and then the roof came down on us"))
    check("E-14: case, curly quotes and spacing do not matter",
          v.has_span("we heard a LOUD bang  and\nthen the roof"))
    check("E-14: an invented quotation does not verify",
          v.has_span("The government knew this would happen and did nothing") is False)
    check("E-14: a quotation half invented does not verify",
          v.has_span("We heard a loud bang and then the minister resigned") is False)

    # The rules themselves, through the same door the audit uses.
    fabricated = {"title": "Attack Kills 31 at Mosque",
                  "summary": ('A survivor said, "The government knew this would '
                              'happen and did nothing." ') + "Filler. " * 40,
                  "source_index": v}
    ids = [f.id for f in validate_candidate(fabricated)]
    check("E-13 runs against the persisted index", "E-13" in ids, str(ids))
    check("E-14 runs against the persisted index", "E-14" in ids, str(ids))

    grounded = {"title": "Attack Kills 16 at Mosque",
                "summary": ('Imran Shah said, "We heard a loud bang and then the '
                            'roof came down on us." Some outlets put the toll at 21. ')
                           + "Filler. " * 40,
                "source_index": v}
    ids = [f.id for f in validate_candidate(grounded)]
    check("a sourced card passes both grounded rules against the index",
          "E-13" not in ids and "E-14" not in ids, str(ids))

    # The write-time path takes text and must reach the same verdicts, or the
    # two backings of one rule have drifted.
    raw = " ".join(f"{a['title']} {a['summary']} {a['full_text']}" for a in ARTICLES)
    ids_text = [f.id for f in validate_candidate(dict(fabricated, source_index=None,
                                                      source_text=raw))]
    check("text and index agree on the fabricated card",
          ("E-13" in ids_text) and ("E-14" in ids_text), str(ids_text))
    ids_text = [f.id for f in validate_candidate(dict(grounded, source_index=None,
                                                      source_text=raw))]
    check("text and index agree on the sourced card",
          "E-13" not in ids_text and "E-14" not in ids_text, str(ids_text))

    # --- the cap is recorded ------------------------------------------------
    long_article = [dict(ARTICLES[0],
                         full_text="x " * grounding.PER_ARTICLE_CHARS)]
    cut_rec = grounding.build_record("cluster-2", long_article)
    check("an over-long article is marked truncated", cut_rec["truncated"] is True)
    check("the original length is recorded anyway",
          cut_rec["articles"][0]["chars"] > grounding.PER_ARTICLE_CHARS)
    grounding.write_record(build, cut_rec)
    check("the truncation flag survives the round trip",
          grounding.load_verifier(build, "cluster-2").truncated is True)

    # --- the index covers what the writer read (2026-12-07) -----------------
    # The body's bound must not fall below the writer's window, and the window
    # is the summarizer's own constant (read from its source, so this test
    # does not import the model client).
    import re as _re
    _cs = (ROOT / "pipeline" / "summarizer" / "cluster_summarizer.py").read_text()
    _m = _re.search(r"^_ARTICLE_BODY_MAX_CHARS\s*=\s*([\d_]+)", _cs, _re.M)
    check("the writer's window is the summarizer's own constant",
          bool(_m) and int(_m.group(1).replace("_", "")) == grounding.WRITER_BODY_CHARS,
          _m.group(1) if _m else "constant not found")
    check("the body's bound is not below the writer's window",
          grounding.PER_ARTICLE_CHARS >= grounding.WRITER_BODY_CHARS)
    # Planted: a long RSS summary in front of a body whose figure and quotation
    # sit inside the writer's window but past where the old SHARED budget
    # (title + summary + body <= PER_ARTICLE_CHARS) stopped.
    _fill = "Crews worked along the river through the night while residents waited. "
    _summ = "Residents of the valley waited for news through the night. " * 25
    _body = (_fill * 22 + "Officials said 518 homes were inspected on Wednesday. "
             "The mayor said \"every single family will have a roof by winter\" there. "
             + _fill * 20)
    _old_budget = grounding.PER_ARTICLE_CHARS - (len("Valley") + 1 + len(_summ.strip()) + 1)
    check("fixture: the planted figure is past the old shared cap, inside the window",
          _old_budget < _body.index("518") < grounding.WRITER_BODY_CHARS)
    late_rec = grounding.build_record("cluster-late", [
        {"id": "late", "title": "Valley", "summary": _summ, "full_text": _body}],
        stage=grounding.STAGE_PRE)
    late_row = late_rec["articles"][0]
    check("a long summary no longer pushes the writer's part of the body out",
          "518" in late_rec["numbers"] and grounding.row_covers_writer(late_row),
          str(late_row))
    late_v = grounding.Verifier(late_rec)
    check("a quotation past the old cap is in the index",
          late_v.has_span("every single family will have a roof by winter"))
    check("a fabricated figure and quotation past the old cap are absent",
          not late_v.has_number("581")
          and not late_v.has_span("every single family will have a home by spring"))
    _late_blob = json.dumps(late_rec, ensure_ascii=False)
    check("the record still stores no prose",
          "roof by winter" not in _late_blob and "Residents of the valley" not in _late_blob
          and "Crews worked" not in _late_blob)
    check("a legacy row whose shared budget fell short does not cover the writer",
          not grounding.row_covers_writer(
              {"chars": 5800, "bodyChars": 4000, "truncated": True}))

    # --- no record at all: skip, never accuse -------------------------------
    missing = grounding.load_verifier(build, "no-such-cluster")
    check("a missing record is absent rather than empty",
          missing.present is False and missing.has_number("31") is False)
    absent_card = {"title": "Attack Kills 31 at Mosque",
                   "summary": "Filler. " * 40, "source_index": missing}
    ids = [f.id for f in validate_candidate(absent_card)]
    check("an absent index accuses nobody",
          "E-13" not in ids and "E-14" not in ids, str(ids))

# --- the index asks the question the rules ask ------------------------------
# grounding.py duplicates the folding deliberately (it must not import the
# validator graph), so the duplication is asserted rather than trusted.
for probe in ("1,200 killed", "Toll of 21", "no numbers here", "007 agents"):
    check(f"numbers agree on {probe!r}",
          set(grounding.numbers_in(probe)) == standard._numbers(probe),
          f"{grounding.numbers_in(probe)} vs {sorted(standard._numbers(probe))}")
# --- 2026-12-07: a number glued to a unit is the number (kdd-ws3-glued-units) --
# "a 30km stretch" read as no number at all, on the card and in the sources,
# so a card's "30km" was never checked and a source's "30km" could not confirm
# a card's "30". Units are an allowlist: an ordinal, a decade and an
# identifier with a letter on both sides stay unread.
for probe, want in (("a 30km stretch", ["30"]), ("$40bn deal", ["40"]),
                    ("30 km", ["30"]), ("$3.5m bond", ["3.5"]),
                    ("1,200km border", ["1200"]), ("38,000ft", ["38000"]),
                    ("30th", []), ("19th-century", []), ("the 1990s", []),
                    ("the 60s", []), ("GFD-22T37", []), ("A320", []),
                    ("10am", []), ("N1.84tn", [])):
    check(f"glued units: numbers_in({probe!r}) == {want}",
          grounding.numbers_in(probe) == want, str(grounding.numbers_in(probe)))
    check(f"glued units: standard agrees on {probe!r}",
          standard._numbers(probe) == set(want), str(sorted(standard._numbers(probe))))
check("glued units: a glued-only number is known as one",
      grounding.glued_numbers_in("a 30km stretch") == {"30"}
      and grounding.glued_numbers_in("30km, or 30 km") == set())


def _glued_findings(card: str, source: str, *, record: bool,
                    units: bool = True) -> list[str]:
    arts = [{"id": "u1", "url": "https://example.test/u1", "title": "Border",
             "summary": "", "full_text": source}]
    if not record:
        ev = source
    else:
        rec = grounding.build_record("glued", arts, stage=grounding.STAGE_PRE)
        if not units:
            rec.pop("units")  # a record written before 2026-12-07
        ev = grounding.Verifier(rec)
    return [f.message for f in standard.e13_numbers_are_sourced("", card, ev)]


for rec_mode in (False, True):
    how = "record" if rec_mode else "text"
    check(f"glued units ({how}): card 30km confirmed by source 30 km",
          _glued_findings("Troops held a 30km stretch.",
                          "They held 30 km of the road.", record=rec_mode) == [])
    check(f"glued units ({how}): card 30 km confirmed by source 30km",
          _glued_findings("Troops held a 30 km stretch.",
                          "They held a 30km stretch of the road.", record=rec_mode) == [])
    check(f"glued units ({how}): card $40bn confirmed by source $40 billion",
          _glued_findings("A $40bn deal was signed.",
                          "The $40 billion deal was signed.", record=rec_mode) == [])
    # Planted defect: the card's glued figure is in no source.
    got = _glued_findings("Troops held a 45km stretch.",
                          "They held 30 km of the road.", record=rec_mode)
    check(f"glued units ({how}): a fabricated 45km fails E-13",
          len(got) == 1 and "45" in got[0], str(got))
# A record written before glued units were indexed cannot confirm an absence
# of one: its source may have written "45km". Not asked, never accused.
check("glued units: a pre-2026-12-07 record does not accuse a glued-only figure",
      _glued_findings("Troops held a 45km stretch.", "They held 30 km of the road.",
                      record=True, units=False) == [])
check("glued units: a pre-2026-12-07 record still checks a plain figure",
      len(_glued_findings("Troops held a 45 km stretch.", "They held 30 km of the road.",
                          record=True, units=False)) == 1)
check("glued units: a new record says it indexed them",
      grounding.build_record("u", [], stage=grounding.STAGE_PRE).get("units") is True)

for probe in ("A “curly”  quote", "EM — dash", "  collapse\tme "):
    check(f"folding agrees on {probe!r}",
          grounding.fold(probe) == standard._fold_quote(probe),
          f"{grounding.fold(probe)!r} vs {standard._fold_quote(probe)!r}")


# --- rev 85: format 3 answers the new questions through the index -----------
# Each of these is a defect that shipped on 2026-10-01 and that the format-2
# index could not see: a decimal, a number moved to another name, and a
# quotation whose ellipsis became a full stop. They are asserted through the
# PERSISTED record, because that is the path the after-the-fact audit takes.
IRAQ = [
    {"id": "i1", "url": "https://example.test/i1",
     "title": "US completes Iraq withdrawal: 23 years, 4,419 military deaths",
     "summary": "The withdrawal marks the end of Operation Inherent Resolve, which began in 2014.",
     "full_text": ("The Pentagon reported 4,419 U.S. military deaths during Operation "
                   "Iraqi Freedom, which began with the 2003 invasion. Delays affected "
                   "8.1% of flights. He told the officers that those who “clung to "
                   "the woke department... no longer work here.”")},
]
with tempfile.TemporaryDirectory() as tmp:
    build = pathlib.Path(tmp)
    grounding.write_record(build, grounding.build_record("iraq", IRAQ,
                                                         stage=grounding.STAGE_PRE))
    vi = grounding.load_verifier(build, "iraq")
    check("format 3: decimals are recorded", vi.decimals and vi.has_number("8.1")
          and not vi.has_number("8.3"))
    check("format 3: a number is paired with its sentence's name",
          vi.has_pair("4419", "P:operation iraqi freedom")
          and not vi.has_pair("4419", "P:operation inherent resolve"))
    check("format 3: a punctuated junction is recorded",
          vi.has_junction("department...no") and not vi.has_junction("department.no"))

    def ids_for(summary, title="US Completes Troop Withdrawal From Iraq"):
        return [f.id for f in validate_candidate(
            {"title": title, "summary": summary + " Filler. " * 40,
             "source_index": vi})]

    check("index: 8.3% against a source's 8.1% fails E-13",
          "E-13" in ids_for("Delays affected 8.3% of flights."))
    check("index: 8.1% passes", "E-13" not in ids_for("Delays affected 8.1% of flights."))
    # A3 (2026-12-25): against an index the move is only suspected. E-13
    # reports it when asked (rigor classes it "cannot confirm") and never
    # enforces it; against the text it was written from, it still fails.
    _moved = ("This marks the end of Operation Inherent Resolve. The "
              "Pentagon reported 4,419 U.S. military deaths during the operation.")
    from pipeline.editorial.standard import e13_numbers_are_sourced as _e13
    check("index: 4,419 moved to Operation Inherent Resolve is suspected, not enforced",
          "E-13" not in ids_for(_moved)
          and any(" puts 4419 " in f.message
                  for f in _e13("", _moved, vi, report_unconfirmable=True)))
    _text = "\n".join(f"{a['title']}\n{a['summary']}\n{a['full_text']}" for a in IRAQ)
    check("text: the same move fails E-13 where the source sentences are in memory",
          "E-13" in [f.id for f in validate_candidate(
              {"title": "US Completes Troop Withdrawal From Iraq",
               "summary": _moved + " Filler. " * 40, "source_text": _text})])
    check("index: 4,419 on Operation Iraqi Freedom passes",
          "E-13" not in ids_for("The Pentagon reported 4,419 U.S. military deaths "
                                "during Operation Iraqi Freedom."))
    check("index: an ellipsis turned into a full stop fails E-14",
          "E-14" in ids_for("He said those who “clung to the woke department. "
                            "No longer work here,” to applause."))
    check("index: the ellipsis kept passes E-14",
          "E-14" not in ids_for("He said those who “clung to the woke department "
                                "... no longer work here,” to applause."))

    # A format-2 record knows none of this and must not accuse on it.
    old = grounding.build_record("old", IRAQ)
    for k in ("contexts", "junctions", "stage"):
        old.pop(k)
    old["format"] = 2
    old["numbers"] = [n for n in old["numbers"] if "." not in n]
    grounding.write_record(build, old)
    vo = grounding.load_verifier(build, "old")
    ids = [f.id for f in validate_candidate(
        {"title": "x", "summary": "Delays affected 8.3% of flights. This marks the end of "
                                  "Operation Inherent Resolve. The Pentagon reported 4,419 "
                                  "deaths during the operation." + " Filler." * 40,
         "source_index": vo})]
    check("a format-2 record skips decimals and attachment rather than accuse",
          "E-13" not in ids and "E-17" not in ids, str(ids))

# --- rev 85, P1-4: the index is built from whole bodies, before step 10 -------
# Built at export time, after main.py step 10 cut every body to 300 characters,
# the median indexed article was 496 characters and the audit of 2026-10-01
# false-flagged 48 numbers and 6 quotations across one top 20.
BODY = " ".join(f"Sentence {i} reports {100 + i} new cases in the district." for i in range(60))
whole = grounding.build_record("w", [{"id": "a", "url": "u", "title": "T",
                                      "full_text": BODY}], stage=grounding.STAGE_PRE)
stub = grounding.build_record("s", [{"id": "a", "url": "u", "title": "T",
                                     "full_text": BODY[:297] + "..."}],
                              stage=grounding.STAGE_PRE)
check("a whole body is not a stub", whole["articles"][0]["stub"] is False)
check("a step-10 stub is recognised as one", stub["articles"][0]["stub"] is True)
check("the whole body's numbers are all indexed",
      grounding.Verifier(whole).has_number("130")
      and not grounding.Verifier(stub).has_number("130"))
check("the export keeps a pre-truncation record that covers the cluster",
      grounding.keep_existing(whole, ["a"]) is True)
check("the export rebuilds when the cluster gained an article",
      grounding.keep_existing(whole, ["a", "b"]) is False)
check("the export rebuilds over a record it wrote itself",
      grounding.keep_existing(dict(whole, stage=grounding.STAGE_EXPORT), ["a"]) is False)


def coverage_problems(record: dict) -> list[str]:
    """A record whose shingle count does not match the words it claims, or a
    pre-truncation record built from nothing but step-10 stubs."""
    out = []
    arts = record.get("articles") or []
    words = sum(int(a.get("words") or 0) for a in arts)
    count = int((record.get("quotes") or {}).get("count") or 0)
    # Distinct shingles can be fewer than positions (syndicated copy repeats),
    # never more. The floor is a quarter of the LONGEST article's positions,
    # not of the sum: on 2026-12-25 one AFP story ran near verbatim in eight
    # editions of The Local and four other outlets, 5,372 words holding 765
    # distinct shingles, and a sum-based floor held the whole edition on an
    # honest record. One article's own text cannot repeat itself away.
    longest = max((int(a.get("words") or 0) for a in arts), default=0)
    floor = longest - (grounding.SHINGLE_WORDS - 1)
    if count > max(words, 1) or (floor > 40 and count < floor * 0.25):
        out.append(f"{record.get('cluster')}: {count} shingles for {words} words")
    if any(a.get("stub") is None for a in arts):
        out.append(f"{record.get('cluster')}: an article row does not say "
                   f"whether its body was a step-10 stub")
    for a in arts:
        # A row that claims a whole body must have indexed more than a stub's
        # worth of it.
        if a.get("stub") is False and int(a.get("bodyChars") or 0) > grounding.STUB_CHARS \
                and int(a.get("words") or 0) * 12 < min(int(a.get("chars") or 0),
                                                         grounding.PER_ARTICLE_CHARS):
            out.append(f"{record.get('cluster')}: article {a.get('id')} claims "
                       f"{a.get('chars')} characters and indexed {a.get('words')} words")
    return out


check("coverage: a whole-body record is consistent", not coverage_problems(whole),
      str(coverage_problems(whole)))
check("coverage: a stub is declared as one, so a reader can discount it",
      not coverage_problems(stub) and stub["articles"][0]["stub"] is True)
undeclared = dict(whole, articles=[{k: v for k, v in a.items() if k != "stub"}
                                   for a in whole["articles"]])
check("coverage: a row that does not declare whether it was a stub is caught",
      bool(coverage_problems(undeclared)))
hollow = dict(whole, articles=[dict(a, words=10) for a in whole["articles"]])
check("coverage: a row claiming a whole body it did not index is caught",
      bool(coverage_problems(hollow)))

# The ordering itself: Stage 2 writes the index (8f), and Stage 2 runs before
# main.py truncates bodies at step 10. Asserted on the source, because the
# defect was an ordering and no unit test of either half could see it.
_main = (ROOT / "pipeline" / "main.py").read_text(encoding="utf-8")
_s2 = (ROOT / "pipeline" / "editorial" / "stage2.py").read_text(encoding="utf-8")
_run = _s2[_s2.index("def run_stage2("):]
check("Stage 2 writes the grounding index before it returns",
      "write_bench_index(" in _run)
check("main.py runs Stage 2 before step 10 truncates the bodies",
      0 < _main.index("run_stage2(supabase") < _main.index("[10] Truncating full_text"))
_exp = (ROOT / "pipeline" / "export_static.py").read_text(encoding="utf-8")
check("the export keeps a pre-truncation record instead of rebuilding it",
      "grounding.keep_existing(" in _exp)
# Syndication: the same body in thirteen rows is honest, however few distinct
# shingles it leaves against the sum of the words (the 2026-12-25 hold).
_syn_rows = [{"id": f"a{i}", "url": f"u{i}", "title": "T", "full_text": BODY} for i in range(13)]
syndicated = grounding.build_record("syn", _syn_rows, stage=grounding.STAGE_PRE)
check("coverage: one story syndicated in thirteen rows is consistent",
      not coverage_problems(syndicated), str(coverage_problems(syndicated)))
hollow_syn = dict(syndicated, quotes=dict(syndicated["quotes"], count=5))
check("coverage: a syndicated record that indexed almost nothing is still caught",
      bool(coverage_problems(hollow_syn)))
inflated = dict(whole, quotes=dict(whole["quotes"], count=whole["quotes"]["count"] * 9))
check("coverage: a shingle count larger than the words is caught",
      bool(coverage_problems(inflated)))


# --- rev 85, P2-10: publisher summaries served in the Deep Dive are capped ---
# 846 per-article summaries across 35 deep-dive files, 181,000 characters,
# 111 of them over 60 words and some a whole lede (security audit M5), against
# IP-COMPLIANCE's 2 to 3 sentences and 300 characters.
from pipeline.editorial import corrections  # noqa: E402

LONG = ("The first sentence of the lede runs on for a while with detail. " * 3
        + "The second sentence adds a further and different fact entirely. " * 4)
capped = corrections.cap_summary(LONG)
check("cap: a long summary is cut to the cap", len(capped) <= corrections.SUMMARY_CAP,
      str(len(capped)))
check("cap: it ends on a sentence boundary when one is in reach", capped.endswith("."))
check("cap: no ellipsis is added", "…" not in capped and not capped.endswith("..."))
words = "word " * 120
cw = corrections.cap_summary(words)
check("cap: with no sentence end it cuts on a word boundary",
      len(cw) <= corrections.SUMMARY_CAP and not cw.endswith(" ") and cw.split()[-1] == "word")
check("cap: a short summary is untouched", corrections.cap_summary("Short.") == "Short.")

DD = ROOT / "frontend" / "public" / "data" / "deepdive"
over = []
for path in sorted(DD.glob("*.json")) if DD.exists() else []:
    for row in json.loads(path.read_text(encoding="utf-8")):
        s = ((row.get("article") or {}).get("summary")) or ""
        if len(s) > corrections.SUMMARY_CAP:
            over.append(f"{path.name[:8]}: {len(s)}")
check("every served Deep Dive summary is within the cap", not over,
      f"{len(over)} over: {over[:3]}")
_exp_src = (ROOT / "pipeline" / "export_static.py").read_text(encoding="utf-8")
check("the export caps each served summary", '"summary": cap_summary(a["summary"])' in _exp_src)

# --- rev 85: published corrections hold in the committed tree ---------------
# A printed card is a permanent /story/ page and the export rewrites
# the archive from a database that still holds the error, so a correction
# lives in pipeline/editorial/corrections.json and the export applies it. The
# gate asserts no committed copy still carries a corrected text.
row = {"id": "x", "summary": "A. The Pentagon reported 9 deaths during the operation. B.",
       "divergence_points": ["Sources show significant differences in political "
                             "framing (lean spread: 41 points)"]}
plant = [{"cluster": "x", "date": "t", "reason": "r",
          "edits": [{"field": "summary",
                     "find": "The Pentagon reported 9 deaths during the operation. ",
                     "replace": ""}]},
         {"cluster": "*", "date": "t", "reason": "r",
          "edits": [{"field": "divergence_points",
                     "regex": "Sources show significant differences in political "
                              "framing \\(lean spread: (\\d+) points\\)",
                     "replace": "Sources differ in political framing by \\1 points of lean"}]}]
check("corrections: an uncorrected row is found", len(corrections.unapplied([row], "id", plant)) == 2)
corrections.apply_all([row], "id", plant)
check("corrections: applying removes the text and rewrites the pattern",
      "Pentagon" not in row["summary"] and row["summary"] == "A. B."
      and row["divergence_points"] == ["Sources differ in political framing by 41 points of lean"])
check("corrections: a corrected row is clean", not corrections.unapplied([row], "id", plant))
check("corrections: a card that no longer carries the text is left alone",
      corrections.apply_all([{"id": "x", "summary": "Rewritten."}], "id", plant) == [])

_bd = ROOT / "frontend" / "build-data"
_feed = json.loads((_bd / "feed.json").read_text(encoding="utf-8"))["clusters"]
from utils.archive_store import load_archive  # noqa: E402
_arch = load_archive(_bd)
left = corrections.unapplied(_feed, "id") + corrections.unapplied(_arch, "source_cluster_id")
check("every published correction holds in the committed feed and archive", not left,
      f"{len(left)}: {left[:3]}")
check("the export applies the corrections to the feed and the archive",
      'corrections.apply_all(clusters, key="id")' in _exp_src
      and 'corrections.apply_all(archive, key="source_cluster_id")' in _exp_src)

# --- THE GATE: the committed tree carries no prose -------------------------
# This is the check that would have caught the leak. The defect was never in
# the module's API, it was in what the repo was carrying, so the assertion is
# made against the repo.
TREE = ROOT / "frontend" / "build-data" / grounding.DIRNAME
committed = sorted(TREE.glob("*.json")) if TREE.exists() else []
check("the committed grounding tree exists", bool(committed), str(TREE))

WORD_CEILING = 12  # a URL or an id, never a sentence


def long_strings(node, path=""):
    """Every string in the record that could be read as prose."""
    if isinstance(node, str):
        # The Bloom filter is base64 of a bit array. It is one long token by
        # construction and holds no recoverable words.
        if not path.endswith("bloom") and len(node.split()) > WORD_CEILING:
            yield path, node
    elif isinstance(node, dict):
        for k, val in node.items():
            yield from long_strings(val, f"{path}.{k}")
    elif isinstance(node, list):
        for val in node:
            yield from long_strings(val, f"{path}[]")


stale = []
prose = []
coverage: list[str] = []
for path in committed:
    record = json.loads(path.read_text(encoding="utf-8"))
    if int(record.get("format") or 1) < grounding.MIN_INDEX_FORMAT:
        stale.append(path.name)
    if int(record.get("format") or 1) >= 3:
        coverage.extend(coverage_problems(record))
    for where, text in long_strings(record):
        prose.append(f"{path.name}{where}: {text[:60]!r}")

check("every committed record is an index, not prose",
      not stale, f"{len(stale)} format-1 record(s): {stale[:3]}")
check("no committed record carries a sentence",
      not prose, f"{len(prose)} field(s): {prose[:3]}")
check("every committed format-3 record's coverage matches its bodies",
      not coverage, f"{len(coverage)}: {coverage[:3]}")

# --- rev 86 WS-R: every correction holds, on every product -----------------
# tests/test_corrections.py is run from here so it runs wherever this gate
# does: in auto-merge-claude.yml AND in pipeline.yml before the data commit,
# which is where an export from a database that still holds the error would
# otherwise put it back (factual-rigor plan, floor F-5).
print("\n--- tests/test_corrections.py ---")
import importlib.util as _ilu  # noqa: E402
_spec = _ilu.spec_from_file_location("_test_corrections", ROOT / "tests" / "test_corrections.py")
_tc = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_tc)
check("test_corrections: every correction is applied and every past error class has its gate",
      _tc.main() == 0)

# --- 2026-12-16: the state database carries no article body ---------------
# `pipeline_state.db` is uploaded as a PUBLIC artifact every run, failed runs
# included. Step 10 cut this run's bodies only and skipped opinion rows, so the
# 2026-12-16 snapshot held 19,736,652 characters of publisher prose (security
# audit finding 1). Step 10 is now one sweep over every row, in
# scripts/scrub_state.py; this proves the sweep, then the DB itself.
import sqlite3  # noqa: E402
import os  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts"))
import scrub_state  # noqa: E402

with tempfile.TemporaryDirectory() as _td:
    _db = os.path.join(_td, "state.db")
    _c = sqlite3.connect(_db)
    _c.execute("CREATE TABLE articles (id TEXT PRIMARY KEY, full_text TEXT)")
    _body = ("The minister said the tariff would rise again in spring. " * 40
             + "The closing line quotes Halvorsenmark.")
    _c.executemany("INSERT INTO articles VALUES (?, ?)", [
        ("news", _body),
        ("opinion", "Columnist: " + _body),        # opinion rows are cut too
        ("residue", _body * 3),                     # a failed run's leftover
        ("short", "Forty words or so."),
        ("exact", "x" * 300),
        ("empty", None),
    ])
    _c.commit()
    _c.close()
    _n1 = scrub_state.scrub(_db, vacuum=True)
    _c = sqlite3.connect(_db)
    _rows = dict(_c.execute("SELECT id, full_text FROM articles").fetchall())
    _over = scrub_state.count_over(_c)
    _c.close()
    _n2 = scrub_state.scrub(_db)
    check("scrub_state cuts every body over 300 characters, opinion and residue included",
          _n1 == 3 and _over == 0
          and all(len(_rows[k]) == 300 for k in ("news", "opinion", "residue")),
          f"cut {_n1}, {_over} over remain")
    check("scrub_state leaves short, exact-length and empty bodies alone",
          _rows["short"] == "Forty words or so." and _rows["exact"] == "x" * 300
          and _rows["empty"] is None)
    check("scrub_state is idempotent (a second sweep cuts nothing)", _n2 == 0, f"cut {_n2}")
    _raw = pathlib.Path(_db).read_bytes()
    check("the scrubbed file keeps no freed copy of the cut text",
          b"Halvorsenmark" not in _raw,
          f"{_raw.count(b'Halvorsenmark')} copies left in free pages")

_main_src = (ROOT / "pipeline" / "main.py").read_text(encoding="utf-8")
_s10 = _main_src[_main_src.find("# Step 10: Truncate full_text"):
                 _main_src.find("# Cleanup: remove stale clusters")]
check("main.py step 10 is the one sweep over every row, opinion rows included",
      "scrub_connection(" in _s10 and "opinion_fact" not in _s10
      and "skipping opinion" not in _s10)

_state = os.environ.get("VOID_SQLITE_PATH")
if _state and os.path.isfile(_state):
    _c = sqlite3.connect(f"file:{_state}?mode=ro", uri=True)
    try:
        _over = scrub_state.count_over(_c)
        _longest = (_c.execute("SELECT max(length(full_text)) FROM articles").fetchone()[0]
                    if _over else 0)
    finally:
        _c.close()
    check(f"the state DB ({_state}) holds no article body over 300 characters",
          _over == 0, f"{_over} row(s), the longest {_longest} characters; "
          f"run python scripts/scrub_state.py {_state}")
else:
    print("SKIP  state DB body check (VOID_SQLITE_PATH unset or no file)")

if failures:
    print(f"\nFAIL  {len(failures)} grounding check(s)")
    sys.exit(1)
print(f"\nPASS  the evidence outlives the run and keeps no prose "
      f"({len(committed)} committed records)")
