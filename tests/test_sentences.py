"""One sentence splitter, and the On Air seal behind it (2026-12-05).

    python tests/test_sentences.py

The 5 Dec edition of On Air read "... clearing the way for the John F." and
stopped, and handed "the 10th U.S. / Circuit Court" and "1:00 p.m. /
Central Time" from one anchor to the other. The cases below are that
edition's, plus the negatives: a stop after an abbreviation that really ends
the sentence must still end it. No LLM, no TTS.
"""

from __future__ import annotations

import datetime
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
os.environ.setdefault("VOID_SQLITE_PATH", str(ROOT / "tests" / ".sentences-test.db"))

from utils.sentences import split_sentences, sentence_end_kind, is_boundary  # noqa: E402
from briefing.radio_script_generator import _sentences  # noqa: E402
from briefing.onair_show import (  # noqa: E402
    Show, Segment, Turn, Context, seal_sentences, template_show, DESK_LEAD,
)

failures: list[str] = []


def check(ok: bool, label: str) -> None:
    print(("  ok   " if ok else "  FAIL ") + label)
    if not ok:
        failures.append(label)


KENNEDY = ("U.S. District Judge Christopher Cooper partially lifted a preliminary injunction on Friday, "
           "clearing the way for the John F. Kennedy Center for the Performing Arts to close its main "
           "building for two years of renovations.")
CIRCUIT = "The administration appealed to the 10th U.S. Circuit Court of Appeals in Denver on Thursday."
CENTRAL = "The hearing opens at 1:00 p.m. Central Time on Monday in the federal courthouse."


def splitter() -> None:
    print("--- the splitter: today's cases ---")
    for s in (KENNEDY, CIRCUIT, CENTRAL):
        got = split_sentences(s + " The court did not say when it would rule.")
        check(got == [s, "The court did not say when it would rule."], f"one sentence: {s[:60]!r}")
    check(_sentences(KENNEDY + " Staff were told on Friday.") == [KENNEDY, "Staff were told on Friday."],
          "On Air's _sentences is the shared splitter")

    print("--- no end at an initial, abbreviation, title, decimal or time ---")
    keep_whole = [
        "Author J. K. Rowling spoke in London on Friday.",
        "Sen. Warren and Rep. Ocasio-Cortez met Gov. Newsom and Lt. Col. Vindman.",
        "Dr. Smith told Mr. Jones and Mrs. Lee that Gen. Milley and Sgt. Ruiz agreed.",
        "Capt. Reyes flew from Washington, D.C. Airport to the U.K. Parliament.",
        "Acme Inc. Chief Executive Jane Roe and Widget Co. Founder John Doe met at St. Louis.",
        "The U.N. Security Council meets at 9 a.m. Eastern on Jan. 5 to discuss Ft. Bragg.",
        "Growth was 3.5 percent and the vote came at 11:30 p.m. local time.",
        "Martin Luther King Jr. Day falls on a Monday, the No. 1 holiday.",
        "Smith vs. Jones went to the Mt. Sinai hospital.",
    ]
    for s in keep_whole:
        check(split_sentences(s) == [s], f"kept whole: {s[:60]!r}")

    print("--- a stop after an abbreviation that ends the sentence still ends it ---")
    ends = [
        ("He moved to the U.S.", "The next day he applied for asylum."),
        ("Talks were held in Washington, D.C.", "On Friday the deal failed."),
        ("The meeting ended at 4 p.m.", "It resumes Monday."),
        ("He bought shares of Acme Inc.", "But the price fell."),
        ("The speech honoured Martin Luther King Jr.", "He spoke for an hour."),
        ("The deal was signed in the U.K.", "“It is done,” the minister said."),
        ("Sales rose 4 percent.", "Officials welcomed the figure."),
        ("Is this the end?", "Nobody knows."),
        ("The answer came quickly!", "Markets rallied."),
    ]
    for a, b in ends:
        check(split_sentences(f"{a} {b}") == [a, b], f"split: {a!r} | {b!r}")
        check(is_boundary(a, b), f"is_boundary: {a!r} | {b!r}")
    check(not is_boundary("the 10th U.S.", "Circuit Court of Appeals ruled."), "no boundary: 10th U.S. | Circuit")
    check(not is_boundary("at 1:00 p.m.", "Central Time on Monday."), "no boundary: p.m. | Central Time")
    check(not is_boundary("for the John F.", "Kennedy Center for the Performing Arts."), "no boundary: John F. | Kennedy")
    check(is_boundary("Malcolm X.", "He spoke."), "an initial before a plain starter ends the sentence")
    check(not is_boundary("He met Dr.", "The Doctor."), "a title never ends a sentence")
    check(not is_boundary("He left", "Officials said."), "an unclosed passage does not end")

    print("--- characters unchanged ---")
    text = "  He said “Go now.” Then he left!  Why? Nobody knows... Later,\n calm.  "
    got = split_sentences(text)
    check(got == ["He said “Go now.”", "Then he left!", "Why?", "Nobody knows...", "Later, calm."],
          f"quotes, ! ? and ellipsis: {got}")
    check(" ".join(split_sentences(KENNEDY + " " + CIRCUIT)) == KENNEDY + " " + CIRCUIT, "pieces rejoin to the text")
    check(split_sentences("") == [] and split_sentences("   ") == [], "empty text, no sentences")

    print("--- how a passage ends ---")
    for text, want in (("clearing the way for the John F.", "initial"), ("the 10th U.S.", "abbreviation"),
                       ("at 1:00 p.m.", "abbreviation"), ("He met Gen.", "title"), ("It was cut off", "unclosed"),
                       ("It ended.", None), ("Why?", None), ("He said “no.”", None),
                       ("Nobody knows...", None), ("", None)):
        check(sentence_end_kind(text) == want, f"sentence_end_kind({text!r}) == {want!r}")


def story(title: str, summary: str, **kw) -> dict:
    row = {"id": f"id-{abs(hash(title)) % 10**8}", "title": title, "summary": summary,
           "consensus_points": [], "divergence_points": [], "source_count": 6}
    row.update(kw)
    return row


def seal() -> None:
    print("--- the seal: completed from the story ---")
    lead_summary = KENNEDY + " The center said it would reopen in 2028. " + CIRCUIT
    ctx = Context(top=[story("Judge lets Kennedy Center close", lead_summary)], date_spoken="Saturday, December 5th")
    show = Show(segments=[Segment("COLD", turns=[Turn("A", KENNEDY.split(" Kennedy Center")[0])])])
    check(sentence_end_kind(show.segments[0].turns[0].text) == "initial", "the cold open as published ends on 'John F.'")
    notes = seal_sentences(show, ctx)
    check(show.segments[0].turns[0].text == KENNEDY, f"the cold open is the whole sentence again ({notes})")

    print("--- the seal: a sentence split across anchors, completed and the remainder taken ---")
    show = Show(segments=[Segment("LEAD", rank=1, turns=[
        Turn("A", "The center said it would reopen in 2028. The administration appealed to the 10th U.S."),
        Turn("B", "Circuit Court of Appeals in Denver on Thursday. Lawyers for the plaintiffs declined to comment."),
    ])])
    seal_sentences(show, ctx)
    t = show.segments[0].turns
    check(len(t) == 2 and t[0].text.endswith(CIRCUIT), f"A reads the whole sentence: {t[0].text[-70:]!r}")
    check(len(t) == 2 and t[1].text == "Lawyers for the plaintiffs declined to comment.",
          f"B no longer repeats its tail: {t[1].text!r}")

    print("--- the seal: no source, the next passage joins ---")
    show = Show(segments=[Segment("SECOND", rank=2, turns=[
        Turn("B", "A paraphrase the story does not carry word for word sets the hearing at 1:00 p.m."),
        Turn("A", "Central Time on Monday, in a courtroom the public may attend."),
        Turn("B", "Another sentence follows here, closed properly."),
    ])])
    seal_sentences(show, Context(top=[], date_spoken="x"))
    t = show.segments[0].turns
    check(len(t) == 2 and t[0].text.endswith("1:00 p.m. Central Time on Monday, in a courtroom the public may attend."),
          f"p.m. / Central Time joined into one passage: {[x.text[-40:] for x in t]}")
    show = Show(segments=[Segment("LEAD", rank=1, turns=[
        Turn("A", "Officials paraphrased here said the money will go to the John F."),
        Turn("B", "Kennedy Center for the Performing Arts, which closes in July."),
    ])])
    seal_sentences(show, None)
    t = show.segments[0].turns
    check(len(t) == 1 and "John F. Kennedy Center" in t[0].text, "an initial at a passage's end joins the next")

    print("--- the seal: a real end at an abbreviation is left alone ---")
    show = Show(segments=[Segment("LEAD", rank=1, turns=[
        Turn("A", "After years abroad, the family finally moved to the U.S."),
        Turn("B", "The next day they applied for asylum in Texas."),
    ])])
    notes = seal_sentences(show, Context(top=[], date_spoken="x"))
    check(len(show.segments[0].turns) == 2 and not notes, "'moved to the U.S.' | 'The next day' untouched")
    src = story("Family moves", "After years abroad, the family finally moved to the U.S. The next day they applied.")
    show = Show(segments=[Segment("COLD", turns=[Turn("A", "After years abroad, the family finally moved to the U.S.")])])
    notes = seal_sentences(show, Context(top=[src], date_spoken="x"))
    check(not notes and show.segments[0].turns[0].text.endswith("the U.S."), "the source ends it there too: kept")

    print("--- the seal: nothing repairs it, the passage is dropped ---")
    desk = Segment("DESK", turns=[Turn("A", DESK_LEAD), Turn("A", "A desk item ends on a title, met Gen."),
                                  Turn("B", "A clean desk item about another story.")])
    desk.desk_ranks = [3, 4]
    show = Show(segments=[desk])
    notes = seal_sentences(show, Context(top=[], date_spoken="x"))
    texts = [x.text for x in show.segments[0].turns]
    check(texts == [DESK_LEAD, "A clean desk item about another story."], f"the cut desk item is dropped: {texts}")
    check(show.segments[0].desk_ranks == [4], f"the desk's ranks follow the drop: {show.segments[0].desk_ranks}")
    check(any("DROPPED" in n for n in notes), "the drop is logged")
    desk = Segment("DESK", turns=[Turn("A", DESK_LEAD), Turn("A", "One desk story ends in the U.S."),
                                  Turn("B", "Another desk story starts with a name.")])
    show = Show(segments=[desk])
    seal_sentences(show, Context(top=[], date_spoken="x"))
    check(len(show.segments[0].turns) == 3, "desk items are never joined across stories")
    show = Show(segments=[Segment("CLOSE", turns=[Turn("A", "A closing line with no stop and nothing after it")])])
    notes = seal_sentences(show, None)
    check(not show.segments and notes, "an unclosed last passage with no repair is dropped, never read")


def template() -> None:
    print("--- the template edition reads whole sentences ---")
    lead = story("Judge clears Kennedy Center closure",
                 KENNEDY + " " + CIRCUIT + " " + CENTRAL + " The center said it would reopen in 2028. "
                 "Staff were told on Friday. Unions objected to the timing.")
    second = story("Storm hits coast", "A storm hit the coast on Friday. Power was cut to thousands. "
                   "Crews from the U.S. Army Corps of Engineers arrived at 6 a.m. Saturday. Schools closed.")
    desk = [story(f"Desk story {k}", f"Desk story number {k} happened in Washington, D.C. on Friday. "
                  f"Officials from the U.N. Development Programme said more on Saturday.") for k in range(3, 11)]
    show = template_show([lead, second] + desk, datetime.datetime(2026, 12, 5, 9, tzinfo=datetime.timezone.utc))
    cold = show.seg("COLD").turns[0].text
    check(cold == KENNEDY, f"the cold open is the first whole sentence: ...{cold[-60:]!r}")
    for sg in show.segments:
        for t in sg.turns:
            k = sentence_end_kind(t.text)
            check(k in (None, "abbreviation") and not t.text.rstrip().endswith((" F.", " U.S.", " p.m.")),
                  f"{sg.kind} passage ends whole: ...{t.text[-50:]!r}")
    lead_text = " | ".join(t.text for t in show.seg("LEAD").turns)
    check("10th U.S. Circuit Court" in lead_text and "1:00 p.m. Central Time" in lead_text,
          "the lead's passages keep 'U.S. Circuit' and 'p.m. Central' together")
    check(not seal_sentences(show, None), "the template edition needs no seal")


def main() -> int:
    splitter()
    seal()
    template()
    if failures:
        print(f"\n{len(failures)} FAILED")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
