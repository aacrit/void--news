#!/usr/bin/env python3
"""One planted defect per rule in docs/EDITORIAL-STANDARD.md.

A validator that has never rejected anything is not a validator. Each case
below plants exactly ONE defect and asserts the rule with that ID fires, and a
clean control asserts none of them fires on good prose. The clean control is
the half that catches an over-eager regex: E-10's first draft flagged
"Mudslides Kill Dozens" as a headline whose location the summary omitted, which
is why that rule is now model-checked (L-07) instead of a regex.

Run: python tests/test_editorial_standard.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.editorial import standard as std  # noqa: E402

CLEAN_SUMMARY = (
    "The central bank raised its benchmark rate by half a point on Tuesday, the "
    "third increase this quarter. Governor Adeyemi said the decision was "
    "unanimous and that the committee would meet again in November. Mortgage "
    "applications fell 12 percent in the week after the announcement, according "
    "to the national lenders association. Two of the five largest banks passed "
    "the increase to savers within a day."
)
CLEAN_TITLE = "Central Bank Raises Rate Half a Point in Third Increase This Quarter"

# (id, candidate, what was planted)
CASES = [
    ("S-01", {"title": CLEAN_TITLE, "summary": CLEAN_SUMMARY,
              "href": "/?story=1f4d8c2a-9b31-4e57-8a0d-6c2f5b7e91a4"},
     "archive-miss homepage query link"),
    ("S-02", {"title": CLEAN_TITLE, "summary": "The rate rose. Markets reacted."},
     "two-sentence summary (the satire-as-news shape)"),
    ("S-03", {"title": CLEAN_TITLE, "summary": CLEAN_SUMMARY.rstrip(".") + " and the"},
     "summary cut off mid-sentence"),
    ("S-04", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + ' Adeyemi called it "a necessary correction.'},
     "unbalanced quotation mark"),
    ("S-05", {"title": "Bank Raises Rate", "summary": "TheThe committee met on Tuesday. " + CLEAN_SUMMARY},
     "doubled capitalized word"),
    ("S-06", {"title": CLEAN_TITLE, "summary": "The U. S. central bank moved first. " + CLEAN_SUMMARY},
     "broken abbreviation spacing"),
    ("E-03", {"title": CLEAN_TITLE, "summary": "The decision affects our borrowers directly. " + CLEAN_SUMMARY},
     "first-person pronoun outside quotes"),
    ("E-04", {"title": CLEAN_TITLE, "summary": CLEAN_SUMMARY + " although the committee was unanimous."},
     "orphan subordinate clause"),
    ("E-05", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + " Adeyemi was charged with fraud in 2019."},
     "criminal allegation with no attribution"),
    # The live defect of 2026-09-21: "Defense Department staffers reportedly
    # likened Jennifer to Yoko Ono" satisfied E-05, because "reportedly" was
    # in its attribution cues, while attributing the claim to no one (brand
    # audit F-14). A hedge names nobody. Advisory until the numbers are in.
    ("E-15", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + " Adeyemi was reportedly charged with fraud in 2019."},
     "a hedge standing in for attribution on a criminal claim"),
    ("E-07", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + " The funds were traced to the Iranian terror regime."},
     "contested terminology in Void's voice"),
    ("E-08", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + " The committee is described as the most hawkish in a decade."},
     "unattributed passive evaluation"),
    ("E-09", {"title": "Army Base Blasts Leave Two Dead",
              "summary": (
                  "Two people died and 14 are missing after explosions at an army base. "
                  "The exact cause of the explosions remains under investigation. "
                  "Details of the unit involved have not been immediately released. "
                  "The number of dead and missing is based on initial reports from the scene. "
                  "Investigations are ongoing to determine the sequence of events. "
                  "The full extent of the damage is still being evaluated.")},
     "a card that is mostly absence of information"),
    # Verbatim from the 2026-09-10 feed, third report of this shape.
    ("S-07", {"title": "Russia Foils Ukrainian Plot Against British Ambassador",
              "summary": CLEAN_SUMMARY + " The FSB said it had foiled an Ukrainian plot "
                                         "against the ambassador."},
     "\"an\" before a consonant sound"),
    ("E-11", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + " Adeyemi told the committee to keep your projections conservative."},
     "second-person pronoun outside quotes"),
    # Verbatim from the 2026-09-10 Colombia gun-permit card, where this
    # sentence sat between a Rubio quote and the request for comment.
    # The live defect of 2026-09-20: a headline death toll no source contained.
    # 22 source articles carried 23 mentions of 16, two of 21, and no 31.
    ("E-13", {"title": "Funerals Held After Suicide Attack Kills 31 at Pakistan Mosque",
              "summary": (
                  "Funerals are underway in Kohat, Pakistan, following a suicide attack "
                  "on Friday that killed at least 31 people. A suicide attacker rammed an "
                  "explosives-laden car into a mosque near a police compound as seven "
                  "gunmen attempted to enter the facility. Other reports state at least "
                  "21 people died, while some outlets reported 16 fatalities. Five police "
                  "officers were among those killed. The attack also injured 57 people. "
                  "The incident occurred during Friday prayers, with officers and their "
                  "families inside the mosque near police headquarters."),
              "source_text": (
                  "16 killed in twin suicide attack in NW Pakistan. At least 16 killed in "
                  "Pakistan car bomb attack near mosque. Suicide attack kills 16 near "
                  "mosque in northwest Pakistan police compound. Pakistan mosque bombing "
                  "kills 16, wounds 57. Some outlets put the toll at 21.")},
     "a death toll in the headline that appears in none of the sources"),
    ("E-12", {"title": "Colombian President Lifts Gun Carry Ban",
              "summary": (
                  "Colombian President Abelardo de la Espriella signed an order on Tuesday "
                  "ending regulations that prohibited law-abiding citizens from carrying "
                  "legally-owned firearms. "
                  "The decree reversed a ban set in place in 2015 by then-President Juan "
                  "Manuel Santos and renewed annually by his successors. "
                  "The decree was signed while US Secretary of State Marco Rubio was "
                  "visiting Colombia. "
                  "Rubio stressed the need for security across the region. "
                  "The judge ruled the images could be harmful to minors. "
                  "The Colombian embassy did not respond to a request for comment about "
                  "the gun law change.")},
     "a sentence that belongs to a different story"),
    # L-02 has said "every quotation is verbatim" since the standard was
    # written, but only an LLM ever judged it, and the critique pass is capped
    # at 20 flash requests a day. A quotation is the one thing a reader may
    # treat as literal. E-14 checks it deterministically, at write time.
    ("E-14", {"title": "Minister Rejects Findings of Water Safety Review",
              "summary": (
                  "Environment Minister Dela Whitcombe rejected the review's findings on "
                  "Thursday, telling reporters outside the ministry, \u201cThis report was "
                  "written by people who have never set foot in the catchment and it is "
                  "worthless.\u201d The review found lead concentrations above the national "
                  "limit at 11 of 40 sampling points. The ministry has not said whether it "
                  "will commission a second review, and the minister declined to take "
                  "further questions on the testing programme itself."),
              "source_text": (
                  "Environment Minister Dela Whitcombe dismissed the review on Thursday. "
                  "\u201cI have real questions about the methodology here,\u201d she told "
                  "reporters outside the ministry. The review found lead above the national "
                  "limit at 11 of 40 sampling points.")},
     "a quotation the source never contains"),
    # rev 85, P1-2. A decimal was invisible: "8.3%" read as 8 and 3, both
    # ignored. Run #385 shipped "8.3% of passengers" unexamined.
    ("E-13", {"title": "Airline Delays Rise Across the Network",
              "summary": "Delays affected 8.3% of passengers on the network last month. "
                         + CLEAN_SUMMARY,
              "source_text": "Delays affected 8.1% of passengers on the network last month, "
                             "the regulator said. Mortgage applications fell 12 percent."},
     "a decimal percentage the sources give differently (8.3% for 8.1%)"),
    ("E-13", {"title": "Talarico Leads Paxton in Texas Senate Race",
              "summary": "Talarico led with 47.6% to Paxton's 44.7% in the final count. "
                         + CLEAN_SUMMARY,
              "source_text": "Talarico finished with 46.7% of the vote and Paxton with "
                             "44.7%, the final count showed. Mortgage applications "
                             "fell 12 percent."},
     "\"47.6% to 44.7%\" against a source that says 46.7%"),
    # rev 85, P1-2. The Iraq card of 2026-10-01: the number exists, attached to
    # another war. "the operation" refers back to Operation Inherent Resolve.
    ("E-13", {"title": "US Completes Troop Withdrawal From Iraq",
              "summary": ("The withdrawal marks the end of Operation Inherent Resolve, a "
                          "mission that began in 2014 to combat the Islamic State group. "
                          "The Pentagon reported 4,419 U.S. military deaths during the "
                          "operation. " + CLEAN_SUMMARY),
              "source_text": ("The withdrawal marks the end of Operation Inherent Resolve, "
                              "which began in 2014.\n"
                              "The Pentagon reported 4,419 U.S. military deaths during "
                              "Operation Iraqi Freedom, which began with the 2003 "
                              "invasion.\nMortgage applications fell 12 percent.")},
     "4,419 deaths attached to Operation Inherent Resolve when the source says Operation Iraqi Freedom"),
    # rev 85, P1-3. The Hegseth card of 2026-10-01 turned an ellipsis into a
    # full stop inside a quotation. The words were all there.
    ("E-14", {"title": "Defense Secretary Addresses Officers at Quantico",
              "summary": ("He told the officers that those who “clung to the woke "
                          "department. No longer work here,” and left the stage. "
                          + CLEAN_SUMMARY),
              "source_text": ("He told the officers that those who “clung to the woke "
                              "department... no longer work here.” Mortgage "
                              "applications fell 12 percent.")},
     "a quotation whose ellipsis became a full stop"),
    # rev 85, P1-5. The Putin card of 2026-10-01, verbatim.
    ("E-16", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + " Separately, two sold-out concerts by Kanye West "
                         "in St. Petersburg, scheduled for October 10 and 11, were "
                         "officially canceled."},
     "a sentence that opens by changing the subject"),
    ("E-17", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY.replace("12 percent", "31 percent"),
              "source_text": "Mortgage applications fell 12 percent. The ferry carried "
                             "31 passengers across the strait."},
     "a sourced number lifted from an unrelated source sentence"),
    ("E-18", {"title": CLEAN_TITLE,
              "summary": CLEAN_SUMMARY + " There are currently 841 active-duty generals "
                                         "and admirals."},
     "a count that goes stale"),
    # 2026-11-24: "Trump Hosts Third Meme Coin Gala"; the summary never said
    # third and E-13 reads digits only.
    ("E-19", {"title": "Trump Hosts Third Meme Coin Gala",
              "summary": CLEAN_SUMMARY,
              "source_text": "Trump hosted a gala for top holders of his coin. "
                             "Mortgage applications fell 12 percent."},
     "an ordinal in the headline that no source carries"),
    # 2026-12-16, card e5579882 verbatim: the cut took sentence 1 and left a
    # lede pointing back at it. Advisory: a repair trigger, never a hold.
    ("E-20", {"title": "Governor Kathy Hochul Announces New Subway Safety Investments Following Fatal Attack",
              "summary": "The security push follows the death of forty-two-year-old Chinese immigrant "
                         "chef Jacky Liang, who was attacked and beaten by three minors on a Brooklyn "
                         "subway platform on November 25. " + CLEAN_SUMMARY},
     "a lede that points back at a sentence that is not there"),
]

# E-20 fires on these real ledes (2026-12-12..16) ...
E20_FIRES = [
    ("Iran Reports Tanker Strike and Directs Armed Forces to Break US Naval Blockade",
     "The incident follows statements from Supreme National Security Council Secretary Mohsen "
     "Rezaei, who announced that Iran has issued orders to its armed forces."),
    ("California Supreme Court Signals Shortfall in Newsom Death Sentence Commutations",
     "This legal limitation directly governs 382 of the 548 condemned inmates."),
    ("Donald Trump Agrees to Deposition in BBC Defamation Lawsuit",
     "However, the broadcaster declined to pay monetary damages, arguing the edit caused no "
     "actionable legal harm."),
    ("Cape Verde President José Maria Neves Wins Second Term in Provisional Results",
     "His performance surpassed the 50 percent threshold required to avoid a runoff."),
]
# ... and stays quiet on their twins, each a real lede the first draft flagged.
E20_QUIET = [
    ("Christine Lagarde Elected as Next Chair of World Economic Forum",
     "The board of trustees of the World Economic Forum voted unanimously on Friday to elect "
     "European Central Bank President Christine Lagarde."),
    ("Israeli Strike Kills Two Doctors Without Borders Staff in Gaza",
     "The medical humanitarian organization Doctors Without Borders stated that its premises were "
     "clearly marked."),
    ("Trump Family Backed Crypto Token Plunges 50 Percent in Sell Off",
     "The stablecoin USD1 briefly lost its dollar peg to drop to 94 cents."),
    ("Two American Airlines Jets Clip Wings at Reagan National Airport",
     "The wingtips of two American Airlines Boeing 737-800 aircraft struck each other Friday evening."),
    ("COP31 Climate Talks Enter Overtime in Antalya Amid Fossil Fuel Dispute",
     "The removal of coal, oil, and gas from the text sparked intense pushback."),
    ("Japan Economy Stalls in Third Quarter as Rising Inflation Squeezes Households",
     "The quarter-on-quarter contraction of 0.02 percent marks the first economic contraction in four quarters."),
    ("India and European Union Sign Free Trade Pact in Brussels",
     "The pact covers a combined market of two billion people."),
    ("European Central Bank Unveils First Major Euro Banknote Redesign",
     "The chosen design, designated as Proposal H, was selected by the governing council."),
    ("Storm Hits Coast", "This week, the storm reached the coast with winds of 90 miles an hour."),
    ("Mayor Rejects Council Budget", "\u201cThis is a disgrace,\u201d the mayor said of the budget on Monday."),
]


S07_MUST_STAY_QUIET = [
    "Turkey is a NATO ally and hosted the talks.",
    "A FIFA spokesperson confirmed the schedule on Monday.",
    "The vote followed a MAGA incumbent's defeat in the primary.",
    "Crews reached the site within an hour of the collapse.",
    "She called it an honest account of what happened.",
    "Protesters carried an umbrella against the rain.",
    "The council approved a unanimous resolution.",
]


def main() -> int:
    ok = True

    # S-07 must stay silent on correct English. An onset-letter rule for
    # letter-named acronyms flagged the first three of these over the archive
    # and caught nothing real, so it was removed rather than tuned.
    for line in S07_MUST_STAY_QUIET:
        found = std.s07_article_agreement(line)
        if found:
            print(f"FAIL: S-07 fired on correct English: {line!r} -> {found}")
            ok = False
    if ok:
        print(f"PASS: S-07 quiet on {len(S07_MUST_STAY_QUIET)} correct constructions")

    # E-15 must stay quiet where the hedge is not the only cover: the same
    # claim attributed to prosecutors is E-05-clean and E-15-clean alike.
    hedged_and_named = std.validate_candidate({
        "title": CLEAN_TITLE,
        "summary": CLEAN_SUMMARY + " Adeyemi was reportedly charged with fraud in 2019, prosecutors said.",
    })
    if any(f.id in ("E-05", "E-15") for f in hedged_and_named):
        print(f"FAIL: E-15 fired beside a real attribution: {[str(f) for f in hedged_and_named]}")
        ok = False
    else:
        print("PASS: E-15 quiet when the claim is also attributed")

    # rev 85: the grounded checks must stay quiet on correct copy, or a cut
    # repair deletes a true sentence.
    quiet = [
        ("decimals that match",
         {"title": "Talarico Leads Paxton in Texas Senate Race",
          "summary": "Talarico led with 47.6% to Paxton's 44.7% in the final count. "
                     + CLEAN_SUMMARY,
          "source_text": "Talarico finished with 47.6 percent of the vote and Paxton "
                         "with 44.7%, the final count showed. Mortgage applications "
                         "fell 12 percent."}),
        ("a number on the operation the source names",
         {"title": "US Completes Troop Withdrawal From Iraq",
          "summary": ("The Pentagon reported 4,419 U.S. military deaths during "
                      "Operation Iraqi Freedom. " + CLEAN_SUMMARY),
          "source_text": ("The Pentagon reported 4,419 U.S. military deaths during "
                          "Operation Iraqi Freedom, which began with the 2003 "
                          "invasion.\nMortgage applications fell 12 percent.")}),
        ("a title on the name in another form",
         {"title": CLEAN_TITLE,
          "summary": "President Donald Trump signed 14 orders on Monday. " + CLEAN_SUMMARY,
          "source_text": "Donald Trump signed 14 orders on Monday, beside President "
                         "Emmanuel Macron. Mortgage applications fell 12 percent. "
                         "It was the bank's third increase this quarter."}),
        ("an elided quotation with the ellipsis kept",
         {"title": "Defense Secretary Addresses Officers at Quantico",
          "summary": ("He told the officers that those who “clung to the woke "
                      "department ... no longer work here,” and left the stage. "
                      + CLEAN_SUMMARY),
          "source_text": ("He told the officers that those who “clung to the woke "
                          "department... no longer work here.” Mortgage "
                          "applications fell 12 percent.")}),
        ("a verbatim quotation across a sentence break",
         {"title": CLEAN_TITLE,
          "summary": ("He said, “The clowns are out. The cowboys are in,” to "
                      "applause. " + CLEAN_SUMMARY),
          "source_text": ("He said: “The clowns are out. The cowboys are in.” "
                          "Mortgage applications fell 12 percent. It was the "
                          "bank's third increase this quarter.")}),
        ("a dated count", {"title": CLEAN_TITLE,
                           "summary": CLEAN_SUMMARY + " The force had 841 generals and "
                                                      "admirals on September 30."}),
        ("a sourced ordinal, in words or digits",
         {"title": "Central Bank Raises Rate in Third Increase",
          "summary": CLEAN_SUMMARY,
          "source_text": "It was the bank's 3rd increase this year. Mortgage "
                         "applications fell 12 percent."}),
        ("First Lady, which is not a count",
         {"title": "First Lady Welcomes the Tree", "summary": CLEAN_SUMMARY,
          "source_text": "The first lady welcomed the tree. Mortgage "
                         "applications fell 12 percent."}),
        ("an ordinal against a record that predates the key",
         {"title": "Trump Hosts Third Meme Coin Gala", "summary": CLEAN_SUMMARY,
          "source_index": __import__("pipeline.editorial.grounding",
                                     fromlist=["Verifier"]).Verifier(
              {"format": 3, "numbers": ["12"]})}),
        ("an ordinary 'Meanwhile' that does not leave the story",
         {"title": CLEAN_TITLE,
          "summary": CLEAN_SUMMARY + " Meanwhile, the committee said it would publish "
                                     "its minutes in November."}),
    ]
    for label, cand in quiet:
        found = [f for f in std.validate_candidate(cand)
                 if f.id in ("E-13", "E-14", "E-16", "E-17", "E-18", "E-19")]
        if found:
            print(f"FAIL: grounded rule fired on {label}: {[str(f) for f in found]}")
            ok = False
        else:
            print(f"PASS: quiet on {label}")

    # E-20 (2026-12-16): the orphan lede, and the twins it must not flag.
    for title, summary in E20_FIRES:
        if not std.e20_orphan_lede(title, summary):
            print(f"FAIL: E-20 did not fire on {summary[:60]!r}")
            ok = False
    for title, summary in E20_QUIET:
        found = std.e20_orphan_lede(title, summary)
        if found:
            print(f"FAIL: E-20 fired on a clean lede: {found[0].message[:120]}")
            ok = False
    if ok:
        print(f"PASS: E-20 fires on {len(E20_FIRES)} orphan ledes and is quiet on "
              f"{len(E20_QUIET)} clean twins")
    if std.VALIDATORS_BY_ID["E-20"].status != std.ADVISORY:
        print("FAIL: E-20 must stay ADVISORY, a repair trigger and never a hold")
        ok = False

    # Clean control: a good card trips nothing.
    clean = std.validate_candidate({
        "title": CLEAN_TITLE, "summary": CLEAN_SUMMARY,
        "href": "/story/1f4d8c2a-9b31-4e57-8a0d-6c2f5b7e91a4/",
    })
    if clean:
        print(f"FAIL: clean control tripped {[str(f) for f in clean]}")
        ok = False
    else:
        print("PASS: clean control trips no rule")

    for rule_id, candidate, planted in CASES:
        findings = std.validate_candidate(candidate)
        ids = {f.id for f in findings}
        if rule_id not in ids:
            print(f"FAIL: {rule_id} did not fire on {planted}; got {sorted(ids) or 'nothing'}")
            ok = False
        else:
            extra = ids - {rule_id}
            note = f" (also {sorted(extra)})" if extra else ""
            print(f"PASS: {rule_id} fired on {planted}{note}")

    # Feed-level rules.
    dupes = std.f02_duplicate_headlines([
        "Senate Passes Border Funding Bill After Overnight Session",
        "Border Funding Bill Passes Senate in Overnight Session",
        "Wildfire Forces Evacuation of Three Coastal Towns",
    ])
    if not any(f.id == "F-02" for f in dupes):
        print("FAIL: F-02 did not fire on two headlines of the same story")
        ok = False
    else:
        print("PASS: F-02 fired on two headlines of the same story")

    if std.f02_duplicate_headlines([
        "Wildfire Forces Evacuation of Three Coastal Towns",
        "Central Bank Raises Rate Half a Point in Third Increase",
    ]):
        print("FAIL: F-02 fired on two unrelated headlines")
        ok = False
    else:
        print("PASS: F-02 quiet on unrelated headlines")

    counts = std.f04_count_match(header_count=12, rendered=12, expected=20)
    if not any("configured feed size" in f.message for f in counts):
        print("FAIL: F-04 did not fire on a self-consistent short render")
        ok = False
    else:
        print("PASS: F-04 fired on a self-consistent short render")

    # Every ID in the registry must have a case or be model-checked.
    covered = {c[0] for c in CASES} | {"F-02", "F-04"}
    missing = [v.id for v in std.VALIDATORS if v.id not in covered]
    if missing:
        print(f"FAIL: no planted defect for {missing}")
        ok = False
    else:
        print(f"PASS: every one of the {len(std.VALIDATORS)} validators has a planted defect")

    return 0 if ok else 1


def test_e13_catches_a_fabricated_number():
    """A number in the card that no source article contains.

    Taken verbatim from the live feed of 2026-09-20. The card headlined
    "Suicide Attack Kills 31 at Pakistan Mosque"; across its 22 sources there
    were 23 mentions of 16, two of 21, and none of 31. The summary said "Other
    reports state at least 21 people died" one sentence later, so the card knew
    the sources disagreed and asserted a third number anyway.

    Every other rule in the standard reads the card alone. This is the first
    that reads it against what it was written from.
    """
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pipeline"))
    from editorial.standard import validate_candidate

    sources = ("16 killed in twin suicide attack in NW Pakistan. At least 16 killed in "
               "Pakistan car bomb attack near mosque. Pakistan mosque bombing kills 16, "
               "wounds 57. Some reports put the toll at 21.")

    bad = {"title": "Funerals Held After Suicide Attack Kills 31 at Pakistan Mosque",
           "summary": "Funerals are underway in Kohat following an attack that killed at "
                      "least 31 people. Other reports state at least 21 people died, "
                      "while some outlets reported 16 fatalities. " + "Filler. " * 40,
           "source_text": sources}
    ids = [f.id for f in validate_candidate(bad)]
    assert "E-13" in ids, f"fabricated number not caught: {ids}"

    good = dict(bad,
                title="Funerals Held After Suicide Attack at Pakistan Mosque Kills 16",
                summary="Most outlets report 16 killed; some report at least 21. "
                        "Reported injuries reach 57. " + "Filler. " * 40)
    assert "E-13" not in [f.id for f in validate_candidate(good)], "correct card failed"

    # 21 and 57 are in the sources and must not fire; nor may a one-digit number.
    assert "E-13" not in [f.id for f in validate_candidate(
        dict(good, summary="Five officers died; 21 hurt, 57 wounded. " + "Filler. " * 40))]

    # No source text: skip rather than accuse. A rule that cannot see the
    # evidence must not claim the card is wrong.
    assert "E-13" not in [f.id for f in validate_candidate(
        {"title": "Kills 31", "summary": "31 died. " + "Filler. " * 40})]
    print("PASS  E-13 catches a fabricated number and spares a sourced one")


def test_e13_appositive_age_is_attached_to_its_name() -> None:
    """`Name, 47,` gives the number to Name; a party in the same sentence is no rival.

    Served 2026-10-03 and failed verify-production: "Kulbergs, 47, of the
    centrist United List party". The sources put 47 beside Kulbergs; one of
    them also mentioned another "United ..." beside 47, and the rival test
    read the party as what 47 counted. The Iraq shape must still fail.
    """
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pipeline"))
    from editorial.standard import validate_candidate

    filler = " The vote closes on Saturday evening. " + "Filler. " * 40
    src = ("Kulbergs, 47, a former businessman, studied in the United States.\n"
           "His United List party is polling at around 20 percent.")
    card = {"title": "Latvians Vote for New Parliament",
            "summary": "Kulbergs, 47, of the centrist United List party, then led a "
                       "four-party coalition." + filler,
            "source_text": src}
    assert "E-13" not in [f.id for f in validate_candidate(card)], \
        [f.message for f in validate_candidate(card) if f.id == "E-13"]

    # The appositive must be sourced beside THAT name: an age the sources give
    # to someone else is not rescued.
    other = dict(card, summary="Silina, 47, of the centrist United List party, then led "
                               "a four-party coalition." + filler)
    other_ids = [f.id for f in validate_candidate(other)]
    assert "E-13" in other_ids or "E-17" in other_ids, other_ids
    print("PASS  E-13 reads an appositive age as its name's, and still refuses another's")


def test_e14_catches_an_invented_quotation() -> None:
    """A quotation must be in the sources; scare quotes and elisions must not fire."""
    from pipeline.editorial.standard import validate_candidate
    sources = (
        "Environment Minister Dela Whitcombe dismissed the review on Thursday. "
        "\u201cI have real questions about the methodology here, and I have said so to "
        "the department,\u201d she told reporters outside the ministry. She called the "
        "sampling regime a \u201cwork in progress\u201d."
    )
    filler = "Filler sentence for length. " * 20

    bad = {"title": "Minister Rejects Water Review",
           "summary": ('She said, "This report was written by people who have never set '
                       'foot in the catchment." ') + filler,
           "source_text": sources}
    assert "E-14" in [f.id for f in validate_candidate(bad)], "invented quotation not caught"

    # Verbatim, with the curly quotes the summarizer straightens on the way out.
    good = dict(bad, summary=('She said, "I have real questions about the methodology '
                              'here, and I have said so to the department." ') + filler)
    assert "E-14" not in [f.id for f in validate_candidate(good)], "verbatim quote failed"

    # An elided quote is checked around the ellipsis, which no source contains.
    assert "E-14" not in [f.id for f in validate_candidate(
        dict(bad, summary='She said, "I have real questions about the methodology ... '
                          'I have said so to the department." ' + filler))]

    # Three words or fewer is a scare quote or a title, not a quotation.
    assert "E-14" not in [f.id for f in validate_candidate(
        dict(bad, summary='She called it a "work in progress" and left. ' + filler))]

    # No source text: skip rather than accuse, exactly as E-13 does.
    assert "E-14" not in [f.id for f in validate_candidate(
        {"title": "Minister Rejects Water Review",
         "summary": 'She said, "Nobody in this ministry believes that number." ' + filler})]
    print("PASS  E-14 catches an invented quotation and spares a verbatim one")


# ---------------------------------------------------------------------------
# rev 86 (factual rigor plan, gaps 1 and 3). Run by `python` in CI as well as
# by pytest: until rev 86 the two tests above sat after a `sys.exit(main())`
# and only pytest ever reached them, while CI runs this file with `python`.
# ---------------------------------------------------------------------------
POINT_SOURCES = (
    "The central bank raised its benchmark rate by half a point on Tuesday. "
    "Governor Adeyemi said the decision was unanimous. Mortgage applications "
    "fell 12 percent in the week after the announcement.\n"
    "“We will not hesitate to act again if inflation persists,” Adeyemi "
    "told reporters at the central bank."
)


def test_points_are_checked_and_a_failing_point_is_dropped() -> None:
    """Gap 1: E-13, E-14, E-16 on each consensus or divergence point."""
    good = "Outlets agree mortgage applications fell 12 percent after the rise."
    unsourced = "Outlets agree the bank closed 37 regional branches."
    invented = ("Adeyemi said “the bank has lost control of prices "
                "entirely” on Tuesday.")
    verbatim = ("Adeyemi said “we will not hesitate to act again if inflation "
                "persists.”")
    shift = "Separately, a court in Lagos fined a telecom operator."
    kept, dropped = std.check_points(
        [good, unsourced, invented, verbatim, shift], POINT_SOURCES)
    assert kept == [good, verbatim], f"wrong points kept: {kept}"
    why = {text: found[0].id for text, found in dropped}
    assert why == {unsourced: "E-13", invented: "E-14", shift: "E-16"}, why

    # Precision: no evidence is "cannot confirm". E-13 and E-14 skip, E-16
    # (which reads the point alone) still runs.
    kept, dropped = std.check_points([good, unsourced, invented, shift], None)
    assert kept == [good, unsourced, invented], kept
    assert [d[0] for d in dropped] == [shift]

    # An index with no record behind it is not evidence either.
    from pipeline.editorial import grounding as G
    kept, _ = std.check_points([unsourced], G.Verifier(None))
    assert kept == [unsourced], "an absent index accused a point"

    # The same question against the persisted index as against the text.
    rec = G.build_record("c", [{"id": "a1", "title": "Bank raises rate",
                                "full_text": POINT_SOURCES}], stage=G.STAGE_PRE)
    kept, dropped = std.check_points([good, unsourced], G.Verifier(rec))
    assert kept == [good] and dropped[0][0] == unsourced

    # Precision: a divergence point attributes a figure to an OUTLET, which no
    # article names beside it. On the committed feed of 2026-10-02, "The Daily
    # Beast and The Hill emphasize ... the 2028 presidential nomination" read
    # as 2028 moved onto "Daily Beast" because a source put 2028 beside
    # another "Daily ..." name. The cluster's outlet names are not counted.
    src = "Vance is weighing a 2028 presidential run, Daily Wire Editor Ben Shapiro said."
    point = "The Daily Beast emphasizes Vance's 2028 presidential ambitions."
    assert std.check_points([point], src)[1], "control: the attachment half fires"
    kept, _ = std.check_points([point], src, outlets=["The Daily Beast", "The Hill"])
    assert kept == [point], "an outlet name was read as what a number counts"
    print("PASS  points: an unsourced number, an invented quotation and a "
          "topic shift are dropped; evidence that is absent drops nothing")


# --- a minimal Stage 2 harness: an in-memory table store and a stub model ---

class _Q:
    def __init__(self, db, name):
        self.db, self.name, self.filters, self.payload = db, name, [], None

    def select(self, _cols):
        return self

    def in_(self, col, vals):
        vals = set(vals)
        self.filters.append(lambda r: r.get(col) in vals)
        return self

    def eq(self, col, val):
        self.filters.append(lambda r: r.get(col) == val)
        return self

    def update(self, payload):
        self.payload = payload
        return self

    def execute(self):
        rows = [r for r in self.db.tables.setdefault(self.name, [])
                if all(f(r) for f in self.filters)]
        if self.payload is not None:
            if self.db.fail_updates:
                raise RuntimeError("write refused")
            for r in rows:
                r.update(self.payload)
            self.db.writes.append((self.name, dict(self.payload)))
        return type("R", (), {"data": [dict(r) for r in rows]})()


class _DB:
    def __init__(self):
        self.tables: dict = {}
        self.writes: list = []
        self.fail_updates = False

    def table(self, name):
        return _Q(self, name)

    def row(self, table, rid):
        return next(r for r in self.tables[table] if r["id"] == rid)


_SUMMARIZER = "summarizer.cluster_summarizer"


def _restores_summarizer(fn):
    """Put the real summarizer module back after a test that stubbed it, so a
    pytest session running other files in this process never sees the stub."""
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **k):
        had = _SUMMARIZER in sys.modules
        saved = sys.modules.get(_SUMMARIZER)
        try:
            return fn(*a, **k)
        finally:
            if had:
                sys.modules[_SUMMARIZER] = saved
            else:
                sys.modules.pop(_SUMMARIZER, None)
    return wrapper


def _stage2(llm: bool):
    """editorial.stage2 with the summarizer replaced by a stub that spends
    nothing: no model is called, and `llm` is what is_available() answers.
    Call only inside a test wrapped by @_restores_summarizer."""
    import types
    pipeline = str(ROOT / "pipeline")
    if pipeline not in sys.path:
        sys.path.insert(0, pipeline)
    fake = types.ModuleType("summarizer.cluster_summarizer")
    fake._content_hash = lambda arts: "h:" + "|".join(sorted(a["id"] for a in arts))
    fake._store_cluster_summary = lambda *a, **k: None
    fake.critique_cards = lambda recs, **k: {}
    fake.summarize_cluster = lambda *a, **k: None
    fake.is_available = lambda: llm
    import summarizer  # noqa: F401  the real (light) package
    sys.modules["summarizer.cluster_summarizer"] = fake
    from editorial import stage2
    return stage2


BODY = (
    "The central bank raised its benchmark rate by half a point on Tuesday, the "
    "third increase this quarter. Governor Adeyemi said the decision was "
    "unanimous and that the committee would meet again in November. Mortgage "
    "applications fell 12 percent in the week after the announcement, according "
    "to the national lenders association. Two of the five largest banks passed "
    "the increase to savers within a day. " * 2
)


def _cluster(db, cid, n_articles, *, title, summary, stub=False, points=None,
             tier="flash"):
    arts = []
    for i in range(n_articles):
        aid = f"{cid}-a{i}"
        body = (BODY[:297] + "...") if stub else BODY
        a = {"id": aid, "title": f"Central bank raises rate ({i})",
             "summary": "", "full_text": body, "source_id": "s1",
             "published_at": "2026-10-02T10:00", "url": f"https://x.test/{aid}"}
        db.tables.setdefault("articles", []).append(a)
        db.tables.setdefault("cluster_articles", []).append(
            {"cluster_id": cid, "article_id": aid})
        arts.append(a)
    db.tables.setdefault("sources", [{"id": "s1", "name": "Wire",
                                      "tier": "international",
                                      "political_lean_baseline": "center"}])
    row = {"id": cid, "title": title, "summary": summary, "summary_tier": tier,
           "source_count": n_articles, "content_type": "reporting",
           "summary_article_hash": "h:" + "|".join(sorted(a["id"] for a in arts))}
    row.update(points or {})
    db.tables.setdefault("story_clusters", []).append(row)
    return arts


def _write_index(build_dir, cid, arts, **over):
    from editorial import grounding as G
    rec = G.build_record(cid, arts, stage=over.pop("stage", G.STAGE_PRE))
    rec.update(over)
    G.write_record(build_dir, rec)


@_restores_summarizer
def test_cached_card_is_judged_against_its_stored_index() -> None:
    """Gap 3: a cached card is checked against its pre-truncation record."""
    import tempfile
    stage2 = _stage2(llm=False)
    build = Path(tempfile.mkdtemp(prefix="void-rigor-"))
    db = _DB()
    bad = " The bank said it would close 73 regional branches by March."
    arts = _cluster(db, "cached", 3, title=CLEAN_TITLE, summary=CLEAN_SUMMARY + bad)
    _write_index(build, "cached", arts)
    out = stage2.review_bench(db, ["cached"], run_critique=False,
                              fresh_ids=set(), build_dir=build)
    card = db.row("story_clusters", "cached")
    assert "73" not in card["summary"], "the unsourced sentence shipped"
    assert card["summary"].startswith("The central bank raised"), card["summary"]
    assert out["survivors"] == ["cached"], out
    r = out["rigor"]
    assert (r["cached_cards"], r["cached_cards_checked"], r["cached_cards_cut"],
            r["cached_sentences_cut"]) == (1, 1, 1, 1), r
    print("PASS  a cached card's number its stored index lacks is cut")


@_restores_summarizer
def test_stub_or_format2_record_cannot_confirm() -> None:
    """Precision: an index the card was not written from never cuts."""
    import tempfile
    from editorial import grounding as G
    stage2 = _stage2(llm=False)
    bad = " The bank said it would close 73 regional branches by March."
    cases = [
        ("stub", dict(stub=True), {}),
        ("format", {}, {"format": 2}),
        ("not-pre-truncation", {}, {"stage": G.STAGE_EXPORT}),
        ("no-record", {}, None),
    ]
    for reason, kw, over in cases:
        build = Path(tempfile.mkdtemp(prefix="void-rigor-"))
        db = _DB()
        arts = _cluster(db, "c1", 3, title=CLEAN_TITLE,
                        summary=CLEAN_SUMMARY + bad, **kw)
        if over is not None:
            _write_index(build, "c1", arts, **over)
        out = stage2.review_bench(db, ["c1"], run_critique=False,
                                  fresh_ids=set(), build_dir=build)
        card = db.row("story_clusters", "c1")
        assert "73" in card["summary"], f"{reason}: a stub-backed absence cut a sentence"
        assert out["survivors"] == ["c1"], f"{reason}: {out}"
        assert out["rigor"]["cached_cards_cannot_confirm"] == {reason: 1}, out["rigor"]

    # A card written from another membership is not judged by this one's index.
    assert stage2.cached_evidence_status(
        {"stage": G.STAGE_PRE, "format": 3, "articles": [{"id": "a"}]},
        ["a"], written_from_members=False) == "membership-changed"
    # An index that does not hold every member cannot clear or accuse.
    assert stage2.cached_evidence_status(
        {"stage": G.STAGE_PRE, "format": 3, "articles": [{"id": "a"}]},
        ["a", "b"], written_from_members=True) == "uncovered"
    # An index cut short of the 2,200 body characters the summarizer read.
    assert stage2.cached_evidence_status(
        {"stage": G.STAGE_PRE, "format": 3, "articles": [
            {"id": "a", "truncated": True, "chars": 5200, "bodyChars": 4000}]},
        ["a"], written_from_members=True) == "short-index"
    assert stage2.cached_evidence_status(
        {"stage": G.STAGE_PRE, "format": 3, "articles": [
            {"id": "a", "truncated": True, "chars": 4200, "bodyChars": 4000}]},
        ["a"], written_from_members=True) == "ok"
    # Per-passage records (2026-12-07): the same long title and summary no
    # longer eat the body's bound, so the row that was short above now covers.
    assert stage2.cached_evidence_status(
        {"stage": G.STAGE_PRE, "format": 3, "articles": [
            {"id": "a", "truncated": True, "chars": 5200, "bodyChars": 4000,
             "bodyIndexed": G.PER_ARTICLE_CHARS}]},
        ["a"], written_from_members=True) == "ok"
    # A row with no body whose summary was cut short of what the writer read.
    assert stage2.cached_evidence_status(
        {"stage": G.STAGE_PRE, "format": 3, "articles": [
            {"id": "a", "truncated": True, "chars": 4000, "bodyChars": 0,
             "bodyIndexed": 0, "summaryChars": 3900, "summaryIndexed": 3000}]},
        ["a"], written_from_members=True) == "short-index"
    print("PASS  stub, format-2, export-stage and missing records cannot "
          "confirm, and cut nothing")


@_restores_summarizer
def test_factual_failure_on_a_thin_cluster_is_dropped_not_kept() -> None:
    """Gap 3: an enforced grounded finding after repair never ships."""
    import tempfile
    stage2 = _stage2(llm=False)
    build = Path(tempfile.mkdtemp(prefix="void-rigor-"))
    db = _DB()
    # A headline cannot be repaired by a cut. Two articles, no model.
    arts = _cluster(db, "thin", 2, title="Central Bank Raise Costs 31 Branches",
                    summary=CLEAN_SUMMARY)
    _write_index(build, "thin", arts)
    # Control: a STYLE failure on the same thin cluster is still kept.
    arts2 = _cluster(db, "style", 2, title=CLEAN_TITLE,
                     summary=CLEAN_SUMMARY + " although the committee was unanimous.")
    _write_index(build, "style", arts2)
    out = stage2.review_bench(db, ["thin", "style"], run_critique=False,
                              fresh_ids=set(), build_dir=build)
    assert "thin" in out["dropped"] and "thin" not in out["survivors"], out
    assert "style" in out["survivors"], "a style-only failure was dropped"
    r = out["rigor"]
    assert r["factual_drops"] == 1 and r["factual_drops_by_rule"] == {"E-13": 1}, r
    assert r["factual_drops_kept_before_rev86"] == 1, r

    # The same headline on a FRESH card, judged against this run's text.
    db2 = _DB()
    _cluster(db2, "fresh", 2, title="Central Bank Raise Costs 31 Branches",
             summary=CLEAN_SUMMARY)
    out = stage2.review_bench(db2, ["fresh"], run_critique=False,
                              fresh_ids={"fresh"}, build_dir=build)
    assert out["dropped"] == ["fresh"], out
    print("PASS  a headline E-13 failure on a 2-article cluster is dropped; "
          "a style failure there is kept")


@_restores_summarizer
def test_failing_point_is_dropped_and_the_card_kept() -> None:
    """Gap 1 at 8d.3: the stored points lose the failure, the card ships."""
    import tempfile
    stage2 = _stage2(llm=False)
    build = Path(tempfile.mkdtemp(prefix="void-rigor-"))
    db = _DB()
    good = "Outlets agree mortgage applications fell 12 percent after the rise."
    bad = "Outlets agree the bank closed 37 regional branches."
    arts = _cluster(db, "pts", 3, title=CLEAN_TITLE, summary=CLEAN_SUMMARY,
                    points={"consensus_points": [good, bad],
                            "divergence_points": ["Separately, a court fined "
                                                  "a telecom operator."]})
    _write_index(build, "pts", arts)
    out = stage2.review_bench(db, ["pts"], run_critique=False,
                              fresh_ids=set(), build_dir=build)
    row = db.row("story_clusters", "pts")
    assert row["consensus_points"] == [good], row["consensus_points"]
    assert row["divergence_points"] == [], row["divergence_points"]
    assert out["survivors"] == ["pts"], out
    r = out["rigor"]
    assert (r["points_checked"], r["points_dropped"]) == (3, 2), r
    assert r["points_dropped_by_rule"] == {"E-13": 1, "E-16": 1}, r

    # A card whose filtered points cannot be written does not ship them.
    db2 = _DB()
    arts = _cluster(db2, "nowrite", 3, title=CLEAN_TITLE, summary=CLEAN_SUMMARY,
                    points={"consensus_points": [bad]})
    _write_index(build, "nowrite", arts)
    db2.fail_updates = True
    out = stage2.review_bench(db2, ["nowrite"], run_critique=False,
                              fresh_ids=set(), build_dir=build)
    assert out["dropped"] == ["nowrite"], out
    assert out["rigor"]["points_write_failed_drops"] == 1
    print("PASS  a point with an unsourced number is dropped from the stored "
          "card, which ships")


@_restores_summarizer
def test_bench_index_keeps_whole_bodies_over_stubs() -> None:
    """8f must not overwrite a whole-body index with the same articles' stubs."""
    import tempfile
    from editorial import grounding as G
    stage2 = _stage2(llm=False)
    build = Path(tempfile.mkdtemp(prefix="void-rigor-"))
    db = _DB()
    arts = _cluster(db, "k", 3, title=CLEAN_TITLE, summary=CLEAN_SUMMARY)
    _write_index(build, "k", arts)                     # yesterday, whole bodies
    for a in db.tables["articles"]:                    # step 10 since
        a["full_text"] = a["full_text"][:297] + "..."
    stage2.write_bench_index(db, ["k"], build_dir=str(build))
    rec = json.loads((build / G.DIRNAME / "k.json").read_text())
    assert not any(a["stub"] for a in rec["articles"]), "stubs replaced bodies"
    # A new member means a new record.
    _cluster(db, "k", 1, title=CLEAN_TITLE, summary=CLEAN_SUMMARY)
    db.tables["cluster_articles"][-1]["article_id"] = "k-new"
    db.tables["articles"][-1]["id"] = "k-new"
    stage2.write_bench_index(db, ["k"], build_dir=str(build))
    rec = json.loads((build / G.DIRNAME / "k.json").read_text())
    assert "k-new" in {a["id"] for a in rec["articles"]}
    print("PASS  8f keeps a whole-body index over the same articles' stubs")


def test_e13_title_case_head_is_not_one_long_name() -> None:
    """A Title Case head's capitals are not a name.

    Run #421 (2026-11-04) held the whole edition: the attachment check read
    "Jakarta Following Wiretapping Investigation" as one name, found no source
    putting 20,000 beside it, and found another "Jakarta ..." beside 20,000 in
    a source. The same head in sentence case passed. A real misattachment in a
    Title Case head, a name the summary also writes, must still fail.
    """
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pipeline"))
    from editorial.standard import validate_candidate

    filler = " Police closed two roads near the parliament. " + "Filler. " * 40
    src = ("About 20,000 people marched past Jakarta Police headquarters on Tuesday.\n"
           "The wiretapping investigation was made public on Monday.\n"
           "Police closed two roads near the parliament.")
    card = {"title": "20,000 Protest in Jakarta Following Wiretapping Investigation",
            "summary": "Thousands marched in Jakarta after a wiretapping investigation "
                       "was made public." + filler,
            "source_text": src}
    found = [f.message for f in validate_candidate(card) if f.id == "E-13"]
    assert not found, found
    lower = dict(card, title="20,000 protest in Jakarta following wiretapping investigation")
    assert "E-13" not in [f.id for f in validate_candidate(lower)]

    moved = {"title": "Operation Inherent Resolve Cost 4,419 US Lives",
             "summary": ("The withdrawal marks the end of Operation Inherent Resolve, "
                         "which began in 2014." + filler),
             "source_text": ("The withdrawal marks the end of Operation Inherent Resolve, "
                             "which began in 2014.\nThe Pentagon reported 4,419 U.S. "
                             "military deaths during Operation Iraqi Freedom.")}
    assert "E-13" in [f.id for f in validate_candidate(moved)], \
        [f.message for f in validate_candidate(moved)]
    print("PASS  E-13 reads names, not Title Case, in a head, and still catches a moved number")


def test_csam_gate_reads_the_cluster_not_one_passing_mention() -> None:
    """CEO 2026-12-17: the CSAM gate (P0 legal) fires on the cluster's title, or
    on a quarter of its members' titles or summaries (ceil(n/4), minimum 1). One
    passing mention in one member's BODY blanked a 23-source story on
    2026-12-16 (the Comey card, `[csam-gate] story 53354f13 blocked`)."""
    import importlib
    pipeline = str(ROOT / "pipeline")
    if pipeline not in sys.path:
        sys.path.insert(0, pipeline)
    cs = importlib.import_module("summarizer.cluster_summarizer")
    topic = "Prosecutors charged the suspect with possessing child sexual abuse material."
    assert cs.is_csam_topic(topic), "the planted topic sentence must match the regex"

    def members(n, *, title_hits=0, summary_hits=0, body_hits=0):
        out = []
        for i in range(n):
            out.append({
                "title": (f"Suspect charged over child sexual abuse material ({i})"
                          if i < title_hits else f"Former FBI director indicted ({i})"),
                "summary": topic if i < summary_hits else "A grand jury returned the charges.",
                "full_text": ("The indictment runs to two pages. " +
                              (topic if i < body_hits else "")),
            })
        return out

    comey = "Former FBI Director James Comey Indicted by Federal Grand Jury"
    # The Comey shape: 23 members, one body mentions the topic in passing.
    assert not cs._cluster_is_csam(comey, members(23, body_hits=1)), \
        "one body mention still blocks a 23-source story"
    # Even every body mentioning it is not the cluster's subject: bodies are not read.
    assert not cs._cluster_is_csam(comey, members(23, body_hits=23))
    # The cluster title names the topic: blocks whatever the members say.
    assert cs._cluster_is_csam("Man Charged With Possessing Child Sexual Abuse Material",
                               members(23))
    # 6 of 23 member titles (ceil(23/4) = 6): blocks; 5 of 23: does not.
    assert cs._cluster_is_csam(comey, members(23, title_hits=6)), "6 of 23 titles must block"
    assert not cs._cluster_is_csam(comey, members(23, title_hits=5))
    # Titles and summaries count together, one per member.
    mixed = members(23, title_hits=3)
    for a in mixed[3:6]:
        a["summary"] = topic
    assert cs._cluster_is_csam(comey, mixed), "3 titles + 3 summaries of 23 must block"
    # A 1-member cluster with a matching summary blocks (the quorum never falls to 0).
    assert cs._cluster_is_csam("Court Hearing Set", members(1, summary_hits=1))
    # Up to four members, one match blocks; five need two.
    assert [cs._csam_member_quorum(n) for n in (1, 2, 3, 4, 5, 8, 9, 23)] == \
        [1, 1, 1, 1, 2, 2, 3, 6]
    assert cs._cluster_is_csam("Court Hearing Set", members(4, title_hits=1))
    assert not cs._cluster_is_csam("Court Hearing Set", members(5, title_hits=1))
    # No members, no title match: nothing to block on.
    assert not cs._cluster_is_csam("Court Hearing Set", [])
    # The single-cluster chokepoint returns the blocked result for a CSAM cluster
    # and never calls the model (is_available is forced True; a call would raise).
    saved = (cs.is_available, cs._smart_generate_json)
    try:
        cs.is_available = lambda: True

        def _no_call(*_a, **_k):
            raise AssertionError("a CSAM cluster reached the model")
        cs._smart_generate_json = _no_call
        res = cs.summarize_cluster(members(1, summary_hits=1), cluster_title="Court Hearing Set")
        assert res and res.get("_csam_blocked") and res["summary"] == "", res
    finally:
        cs.is_available, cs._smart_generate_json = saved
    print("PASS  CSAM gate: title or a quarter of member titles/summaries blocks; "
          "one body mention in 23 does not")


# A3 (2026-12-25): E-13's name test cut true sentences. Over 26 editions it
# made 69 final-check cuts, and all ten a reviewer read against the
# publisher's page were true. Each shape below is one of them, planted with
# synthetic one-line sources, and none may be flagged, at write time or by the
# cut. The Iraq shape (a number moved to a rival operation) must still be.
TRUE_NAME_SHAPES = [
    ("a list of four people, each with a number",
     "Andy Duong got 100 years, Andre Mills 40 years, Andre Jones up to 75 years "
     "and Ali Khan 15 years.",
     "The judge sentenced Andy Duong to 100 years and Andre Mills to 40 years.\n"
     "Jones, 55, faces up to 75 years.\nAli Khan received 15 years."),
    ("a title and full name against a title and bare surname",
     "Prime Minister Andy Burnham unveiled a plan to replace the 700-year-old "
     "House of Lords.",
     "Prime Minister Burnham called the 700-year-old chamber out of date."),
    ("a body spelled out against the same body abbreviated",
     "The United States Senate voted 71 to 27 on Monday to confirm the nominee.",
     "The Senate voted 71-27 on Monday after a long debate in which United States "
     "trade officials testified."),
    ("a title written two ways",
     "His final film as director was the 2024 legal thriller Juror Number 2.",
     "His last film, Juror No. 2, came out in 2024."),
    ("a date beside an organisation",
     "Al Nassr will next play on December 27, the league said.",
     "The league resumes on December 27 with Al Ittihad at home.\nAl Nassr lead the table."),
    ("a benchmark named with its country",
     "US West Texas Intermediate crude settled at $76.68 a barrel.",
     "West Texas Intermediate, which traders watched closely all week, settled at "
     "$76.68 a barrel, US Energy Department data showed."),
]


def test_e13_name_test_spares_true_shapes() -> None:
    """A3: the strong form cuts the Iraq shape and none of six true ones."""
    from pipeline.editorial import standard as std
    from pipeline.editorial import derived_grounding as dg
    from pipeline.editorial import grounding as G
    for label, sent, src in TRUE_NAME_SHAPES:
        found = [f.message for f in std.e13_numbers_are_sourced("", sent, src)]
        assert not found, f"{label}: {found}"
        kept, cuts = dg.repair_card(sent, src)
        assert kept == sent and not cuts, f"{label}: cut {cuts}"
    iraq_sent = ("The Pentagon reported 4,419 U.S. military deaths during "
                 "Operation Inherent Resolve.")
    iraq_src = ("The withdrawal ends Operation Inherent Resolve, which began in 2014.\n"
                "The Pentagon reported 4,419 U.S. military deaths during Operation "
                "Iraqi Freedom, which began in 2003.")
    found = [f.message for f in std.e13_numbers_are_sourced("", iraq_sent, iraq_src)]
    assert found and "operation inherent resolve" in found[0], found
    kept, cuts = dg.repair_card(iraq_sent, iraq_src)
    assert cuts and not kept, (kept, cuts)
    # Against a committed index the same Iraq line is only suspected: E-13
    # reports it when asked, never on its own (the enforcing callers).
    rec = G.build_record("c-a3", [{"id": "a1", "url": "https://example.org/1",
                                   "title": "t", "summary": "", "full_text": iraq_src}],
                         stage=G.STAGE_PRE)
    v = G.Verifier(rec)
    assert not std.e13_numbers_are_sourced("", iraq_sent, v), "enforced against an index"
    assert std.e13_numbers_are_sourced("", iraq_sent, v, report_unconfirmable=True)
    kept, cuts = dg.repair_card(iraq_sent, v)
    assert not cuts, cuts
    # The empty remainder: a name whose words after the first are fillers has
    # nothing to test and is never a rival, against the index either.
    juror = TRUE_NAME_SHAPES[3]
    rec = G.build_record("c-a3j", [{"id": "a1", "url": "https://example.org/1",
                                    "title": "t", "summary": "", "full_text": juror[2]}],
                         stage=G.STAGE_PRE)
    assert not std.e13_numbers_are_sourced("", juror[1], G.Verifier(rec),
                                           report_unconfirmable=True)
    print("PASS  E-13 name test: six true shapes spared, the Iraq shape still cut in "
          "Stage 2 and only reported against an index")


# A4 (2026-12-25): numbers read as they are written, planted both ways. Each
# row is (label, card sentence, a source that supports it, one that does not).
WRITTEN_NUMBERS = [
    ("a clock time gives its hour only",
     "The closure starts at 10:00 p.m. on Friday.",
     "The closure starts at 10 p.m. on Friday.",
     "The closure starts at 9 p.m. on Friday."),
    ("a clock time's minutes are not asked",
     "The closure runs from 11:01 p.m. on Friday.",
     "The closure runs from 11 p.m. on Friday.",
     "The closure runs from 9 p.m. on Friday."),
    ("a source's day ordinal is the day",
     "The outbreak was declared over on November 11.",
     "The outbreak was declared over on the 11th of November.",
     "The outbreak was declared over on the 12th of November."),
    ("a spelled number of ten or more is checked",
     "Rioters injured forty-three officers.",
     "Rioters injured 43 officers.",
     "Rioters injured 34 officers."),
    ("a source's spelled number confirms a card's digits",
     "Rioters injured 43 officers.",
     "Rioters injured forty-three officers.",
     "Rioters injured thirty-four officers."),
    ("a spelled mantissa is the number, as a digit one is",
     "The fund raised fifteen million dollars.",
     "The fund raised $15 million.",
     "The fund raised $16 million."),
    ("twenty,000 is not read as 0",
     "About twenty,000 people marched.",
     "About 20,000 people marched.",
     "About 30,000 people marched."),
]


def test_e13_reads_numbers_as_written() -> None:
    from pipeline.editorial import standard as std
    from pipeline.editorial import grounding as G

    def absent(sent, src):
        return [f.message for f in std.e13_numbers_are_sourced("", sent, src)
                if "appears in none" in f.message]
    for label, sent, good, bad in WRITTEN_NUMBERS:
        assert not absent(sent, good), f"{label}: {absent(sent, good)}"
        assert absent(sent, bad), f"{label}: the wrong source passed"
    # Neither side asks what the writer did not write.
    assert G.numbers_in("at 6:42 p.m. and 6:00 a.m.") == []
    assert G.numbers_in("twenty seventeen, nineteen forty-eight, seven billion, "
                        "the twenty-first century, three people") == []
    assert G.numbers_in("seven billion eight hundred million") == ["7.8"]
    # A record written before spelled numbers were read cannot confirm their
    # absence: the card's spelled-only number is not asked of it.
    rec = G.build_record("c-a4", [{"id": "a1", "url": "https://example.org/1", "title": "t",
                                   "summary": "", "full_text": "Rioters injured forty-three officers."}],
                         stage=G.STAGE_PRE)
    assert rec.get("spelled") is True
    old = dict(rec)
    old.pop("spelled")
    old["numbers"] = [n for n in rec["numbers"] if n != "43"]
    assert absent("Rioters injured forty-three officers.", G.Verifier(rec)) == []
    assert absent("Rioters injured forty-three officers.", G.Verifier(old)) == []
    assert absent("Rioters injured 43 officers.", G.Verifier(old))
    print("PASS  E-13 reads clock hours, day ordinals and spelled numbers as written, "
          "both ways")


def test_a1_gates() -> None:
    """A1 (2026-12-25): the five gates for the 2026-12-20 and 12-24 errors,
    planted with synthetic one-line sources."""
    from pipeline.editorial import standard as std
    from pipeline.editorial import derived_grounding as dg
    # Unit conversion: two source figures joined as one measure.
    bad = "Officials said it can hit targets within 250km, or up to 186 miles, of the border."
    assert std.unit_conversion_problems(bad)
    for ok in ("It can hit targets within 250km (155 miles).", "It weighs 50 kg (110 pounds).",
               "It reached 40C (104F).", "The trail runs 15 km (9 miles)."):
        assert not std.unit_conversion_problems(ok), ok
    assert std.unit_conversion_problems("It reached 40C (120F).")
    assert not std.unit_conversion_problems("The trail runs 15 kilometers (10 miles).")
    src = "Officials said it can hit targets within 250km of the border.\nA caption said up to 186 miles."
    ids = [f.message for f in std.e13_numbers_are_sourced("", bad, src)]
    assert any("do not convert" in m for m in ids), ids
    kept, cuts = dg.repair_card(bad, src)
    assert kept == "Officials said it can hit targets within 250km of the border.", kept
    assert cuts and "186" in cuts[0].sentence, cuts
    # Bare referent: cut when E-20 fires and the repair changes nothing.
    head = "Streamer Debuts New Fantasy Series Amid Protests"
    summ = "The company carries $87 billion in debt after its merger. The series retells the books."
    new, kcuts, lede = dg.after_cut(head, summ, ["All sources report the streamer debuted a series."])
    assert new == "The series retells the books." and kcuts and lede is None, (new, kcuts)
    new, kcuts, lede = dg.after_cut(head, summ, ["The streamer debuted a new fantasy series on Thursday."])
    assert lede and "The company" in new and not kcuts, (new, kcuts, lede)
    assert dg.bare_referent_lede(head, "The streamer debuted it. The company said more.") is None
    # E-16 on points: a point that calls its own subject separate or unrelated.
    for p in ("One outlet featured a separate military test of a ballistic missile.",
              "One outlet covered licensing issues unrelated to the ban.",
              "One outlet covered a deportation drive, which was unlinked to the strikes."):
        assert [f.id for f in std.validate_point(p)] == ["E-16"], p
    for p in ("Police said the fire was not linked to the protest.",
              "One outlet gave the seismic readings, which other outlets omitted.",
              "Reuters reported two separate attacks on the convoy."):
        assert not std.validate_point(p), p
    # A number on another verb (derived products).
    ev = dg.Evidence("Rioters injured 43 officers, police said. Thirteen were taken to hospital.")
    assert dg.check_predicate("Police were hospitalizing forty-three injured officers.", ev)
    assert dg.check_predicate("Rioters left forty-three officers injured.", ev) is None
    assert dg.check_predicate("Thirteen officers were hospitalized.", ev) is None
    # A false consensus.
    pt = "All sources report arms sales totaling nearly seven billion dollars."
    assert std.consensus_overclaim(pt, ["Plan for $6bn sale", "$6 billion in arms approved",
                                        "Nearly $7bn package"])
    assert not std.consensus_overclaim(pt, ["Nearly $7bn package", "$6bn sale"])
    assert not std.consensus_overclaim("The sales total nearly seven billion dollars.",
                                       ["Plan for $6bn sale", "$6 billion in arms approved"])
    print("PASS  A1 gates: unit conversion, bare referent, point off story, predicate, "
          "false consensus")


ALL_TESTS = (
    test_csam_gate_reads_the_cluster_not_one_passing_mention,
    test_e13_name_test_spares_true_shapes,
    test_e13_reads_numbers_as_written,
    test_a1_gates,
    test_e13_catches_a_fabricated_number,
    test_e13_appositive_age_is_attached_to_its_name,
    test_e13_title_case_head_is_not_one_long_name,
    test_e14_catches_an_invented_quotation,
    test_points_are_checked_and_a_failing_point_is_dropped,
    test_cached_card_is_judged_against_its_stored_index,
    test_stub_or_format2_record_cannot_confirm,
    test_factual_failure_on_a_thin_cluster_is_dropped_not_kept,
    test_failing_point_is_dropped_and_the_card_kept,
    test_bench_index_keeps_whole_bodies_over_stubs,
)


def _run_all() -> int:
    rc = main()
    for fn in ALL_TESTS:
        try:
            fn()
        except AssertionError as e:
            print(f"FAIL  {fn.__name__}: {e}")
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(_run_all())
