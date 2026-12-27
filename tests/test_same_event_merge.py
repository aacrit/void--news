#!/usr/bin/env python3
"""Hand-labelled fixtures for the Stage 2 same-event merge gate.

Every case is a real pair from the live feed, labelled by reading the two
stories. The positives are the duplicates the 2026-09-06 feed shipped; the
negatives are the pairs the disabled Phase 7 merge actually fused, which is the
failure this gate exists not to repeat.

topic_coherence is deliberately absent: it scores any shared word as on topic
and reported 1.00 on the Assam cluster at a true precision of 0.25.

Run: python tests/test_same_event_merge.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

from editorial.same_event import (  # noqa: E402
    coherence_cuts,
    entity_outliers,
    MODAL_MIN_STEMS,
    ambient_stems,
    incoherent_members,
    should_merge,
    specific_stems,
)

T0 = "2026-09-05T02:00:00+00:00"
T1 = "2026-09-05T05:00:00+00:00"
NYT = {"new", "york", "time"}

# (name, title a, title b, ts a, ts b, mastheads, should merge)
CASES = [
    # ---- the duplicates the 09-06 feed shipped -------------------------------
    ("nepal rescue 46/9",
     "Rescuers Pull Two People Alive From Nepal Debris 10 Days After Flash Floods",
     "Nepali Woman Found Alive in Collapsed Home Days After Mourning Began",
     "2026-09-05T08:19:18+00:00", "2026-09-05T07:55:59+00:00",
     NYT | {"newsmax", "haven", "regist"}, True),
    ("pentagon polygraph 12/8",
     "Pentagon Orders Polygraph Tests for 50 Officials in Classified Leak Investigation",
     "Defense Secretary Hegseth Faces Scrutiny Amid Pentagon Purges, Leak Hunt",
     "2026-09-05T02:55:58+00:00", "2026-09-05T10:00:00+00:00",
     NYT | {"cbs", "news", "express", "tribun"}, True),
    ("scotus retelling",
     "Supreme Court Rules on Transgender Care Ban in 6-3 Decision",
     "Supreme Court Upholds Tennessee Law Restricting Care for Minors",
     T0, T1, set(), True),

    # ---- what the disabled Phase 7 pass actually fused -----------------------
    ("tesla probe vs us open",
     "Federal Regulators Open Probe Into Tesla Cybercab Autonomous Driving",
     "Alcaraz, Sabalenka into US Open last 16", T0, T1, set(), False),
    ("idf lebanon vs russian drones",
     "IDF Strikes Hezbollah Targets in Southern Lebanon",
     "Russian Drone Strikes Hit Ukraine's SBU Headquarters", T0, T1, set(), False),
    ("iran war vs gas prices",
     "Iran War Day 189: Tehran Signals Talks",
     "US Gas Prices Fall for Fifth Straight Week", T0, T1, set(), False),
    ("putin pause vs judge order",
     "Putin Suspends Kyiv Strikes for 72 Hours as US Envoys Meet for Talks",
     "Judge Orders Trump Administration to Restore Foreign Aid Payments",
     T0, T1, set(), False),

    # ---- two mass-casualty stories on one day are still two stories ----------
    ("greek jet vs cape verde bus",
     "Greek Air Force F-4 Phantom Jet Crashes at Athens Airshow, Killing Two",
     "Cape Verde Bus Crash Kills 25, Most of Them Students", T0, T1, set(), False),

    # ---- same country, different event --------------------------------------
    ("nepal rescue vs singapore posts",
     "Rescuers Pull Two People Alive From Nepal Debris 10 Days After Flash Floods",
     "Singapore Probes 'Shameful' Xenophobic Posts on Nepal-Tibet Flood, Air India",
     T0, T1, set(), False),

    # ---- the masthead trap: shared entities that are an outlet name ----------
    ("masthead-only overlap",
     "New York Times Wins Pulitzer for Investigation",
     "New York Prosecutors Charge Two in Subway Assault", T0, T1, NYT, False),

    # ---- the temporal conjunct ----------------------------------------------
    ("same story, four days apart",
     "Pentagon Orders Polygraph Tests for 50 Officials in Classified Leak Investigation",
     "Pentagon Orders More Polygraph Tests in Classified Leak Inquiry",
     "2026-09-01T02:00:00+00:00", "2026-09-05T02:00:00+00:00", set(), False),
]


# Coherence fixtures. Each is a real cluster from the 09-06 feed, with its
# member headlines, and the members a reader would say do not belong.
# `want` is the set of member indices that must be flagged.
COHERENCE = [
    ("arctic tanker", [
        "Russia's giant Vostok Oil loads first crude on Arctic tanker",
        "KONGSBERG StrikeMaster Deploys to Jan Mayen for NATO Arctic Exercise",
        "Can the EU find its energy independence in the Arctic?",
        "Russia's Giant Vostok Oil Loads First Crude on Arctic Tanker - Bloomberg.com",
        "Who will control the Arctic? Growing power struggle between Russia, China and the US",
        "China-Russia first Arctic on-site sea-ice observation sheds light on climate change",
    ], {1, 2, 4, 5}),
    ("pickaxe mountain", [
        "Trump Says US May Hit Iran's Pickaxe Mountain Soon - NTD News",
        "Trump's war in Iran is driving the worst wave of pirate attacks in decades",
        "Iran war latest: Iranian oil tanker targeted in US strike, says state media",
        "'Small potatoes for us': Trump plays down Iran conflict, threatens to hit Pickaxe Mountain",
        "Iran War Day 190: Trump Calls Iran War 'Small Potatoes,' Suggests U.S. May Attack Pickaxe Mountain",
        "Amid Iran war stalemate Trump says may hit Pickaxe Mountain 'very soon'",
        "Morning recap",
    ], {6}),
    # Ten reports of one death, differently worded, are one story. A rule that
    # compares each member to the cluster TITLE flags the four that say "halt"
    # where the title says "suspends"; comparing to the cluster's own modal
    # vocabulary keeps them.
    ("putin ceasefire, differently worded", [
        "Putin Suspends Kyiv Strikes for 72 Hours as US Envoys Meet for Talks",
        "War in Ukraine: Putin, Zelensky order pause in strikes",
        "Putin orders three-day halt to strikes on Kiev",
        "Putin orders three-day pause to strikes on Ukraine as US delegation arrives in Moscow",
        "Putin pauses strikes on Kiev",
        "Kremlin confirms 72-hour pause in strikes on Kyiv",
    ], set()),
    # Every member is the same subject; nothing should be flagged.
    ("gloria steinem", [
        "Gloria Steinem was a fierce Trump critic: What she said about the president",
        "Gloria Steinem's Life Between Art and Activism",
        "My Friend Gloria Steinem. Plus. . .",
        "Extended interview: Gloria Steinem",
        "Gloria Steinem Was the Godmother of Neoliberal Feminism - TheWire.in",
        "Look back: Gloria Steinem on the founding of Ms. Magazine",
    ], set()),
    # ---- the 2026-09-09 production over-trim ---------------------------------
    # A big cluster's modal vocabulary SHRINKS as it grows: 62 members of the
    # Iran strike cluster produced exactly three modal stems, so every report
    # phrased differently read as foreign. The cluster HEADLINE does not shrink,
    # which is why removal now needs both signals. Each member below was really
    # deleted from the live feed that day.
    ("iran strike, real over-trim", [
        "US Destroys Five Iranian Tankers in Strait of Hormuz",
        "Oil surges as US destroys five Iranian tankers",
        "Tankers ablaze after US strike, oil markets react",
        "Five tankers destroyed in US strike on Iranian oil fleet",
        "Oil above $100 after tankers destroyed in Hormuz strike",
        "US strike destroys Iranian tankers, oil jumps",
        # These four were really deleted from this cluster on 2026-09-09.
        # Each is the same story in different words, and each shares a stem
        # with the cluster headline even though it shares none of the three
        # modal stems the 62-member cluster produced.
        "US Targets Iranian Ships Near Kharg Island in Response to Attack",
        "War in the Middle East: Iran attacks US base in Jordan, 10 wounded",
        "U.S. denies claims Iran struck two American vessels in retaliation",
        "Iran's retaliatory missiles: sound and fury, signifying nothing",
        # Genuine contamination: must still go.
        "Makinde: Blockade of Obi's convoy confirms APC's desperation",
        "Tuesday's Final Word",
    ], {10, 11}, "US Destroys Five Iranian Tankers; Iran Strikes Jordan, Oil Surges"),

    # "Trump hails 'really big night' for populists in German elections" was
    # deleted from a cluster titled "Trump hails AfD win in Germany's
    # Saxony-Anhalt". They are the same sentence twice.
    ("afd win, real over-trim", [
        "Trump hails AfD win in Germany's Saxony-Anhalt election",
        "Trump hails 'really big night' for populists in German elections",
        "German economy frets about Saxony-Anhalt election results",
        "German Establishment Responds To Its Ballot Box Drubbing",
        "AfD sweeps Saxony-Anhalt in historic state election win",
        "Far-right AfD takes Saxony-Anhalt, Merz under pressure",
        "Liam Rooney gives an instant reaction to FSU's 27-24 loss",
    ], {6}, "Trump hails AfD win in Germany's Saxony-Anhalt"),

    # The guard must not resurrect genuine contamination: a plane-crash cluster
    # keeps its own coverage and still sheds a college football recap.
    ("amazon crash keeps its own, sheds the rest", [
        "Amazon Cargo Jet Crashes on Approach to Miami",
        "Miami crash: NTSB opens investigation into Amazon cargo jet",
        "Amazon cargo plane down near Miami, three crew aboard",
        "Cargo jet crash in Miami kills three, Amazon confirms",
        "Amazon cargo jet crash: what we know about the Miami disaster",
        "Investigators comb Miami site of Amazon cargo jet crash",
        # Really deleted from this cluster on 2026-09-09, and really the
        # same story.
        "Amazon freighter in crash was transporting contact lenses",
        "Pilot of Amazon cargo jet told wife his career was over",
        # Genuine contamination: must still go.
        "Liam Rooney gives an instant reaction to FSU's 27-24 loss",
        "Green groups file complaint over EU water protection review",
    ], {8, 9}, "Amazon Cargo Jet Pilot Reportedly Told Wife Career Over After Miami Crash"),

    # A hyphen must not make a near-identical headline read as foreign.
    ("hyphen artifact", [
        "Germany's Far-Right AfD Poised for Historic State Election Victory",
        "Germany's Far Right Heads for Historic State Win - Bloomberg.com",
        "AfD leads Saxony-Anhalt election polls ahead of historic state vote",
        "Far-right AfD on course for first state election win in Saxony-Anhalt",
    ], set()),
]


# ---------------------------------------------------------------------------
# The 2026-09-10 run: six merges, five of them wrong
# ---------------------------------------------------------------------------
# The first day 8d.15 ran on normalized headlines. Every decision below is one
# the run really made, recovered from its log, and the anchors it recorded are
# the whole diagnosis: the five wrong merges anchored on the day's own ambient
# vocabulary or on a cardinal number, and the one correct merge anchored on
# `assassin` and `anniversari`, words nothing else that day used.
#
# These need the bench, because "ambient" is only meaningful relative to the
# headlines the gate is comparing. The bench below is the 35 candidates plus
# the six absorbed headlines, as it stood at 8d.15.

BENCH_0910 = [
    "Trump Promises $5,000 Dividend to Americans if Republicans Win Midterms",
    "Trump Predicts Oil Prices Will Fall After Midterm Elections",
    "US Crude Oil Tops $100 Per Barrel Amid Escalating Middle East Conflict",
    "Trump Rolls Back Some Tariffs, Escalates Trade War With Canada",
    "Supreme Court Blocks Missouri's GOP-Favored Congressional Map",
    "Houthis Seize Yemen's Strategic Mocha Port, Threaten Bab al-Mandab",
    "India Hosts BRICS Summit; China's Xi Jinping Attends",
    "Colombian President Lifts Gun Carry Ban, Reversing 2015 Restriction",
    "Israel Orders UK to Close East Jerusalem Consulate in 30 Days",
    "August 2026 Ties as Hottest Month Ever Recorded Globally",
    # the six the run absorbed
    "Cargo Ship Fire at Chinese Port Kills 25, Injures Five",
    "German Far-Right AfD Wins Saxony-Anhalt; Merz Under Pressure",
    "Trump Predicts Iran War Ends After Midterms; Tehran Ready to Escalate",
    "Trump Honors Charlie Kirk on Assassination Anniversary",
    "Trump Pledges $5,000 Payments to Adults if GOP Wins",
    "Trump Touts US as Top Oil Producer After Venezuela Deal",
]

# (name, survivor, absorbed, bench, should merge)
BENCH_CASES = [
    # An industrial fire in a Qingdao shipyard and a naval exchange in the
    # Strait of Hormuz, joined on a cardinal number and a maritime noun, and
    # printed at rank 1 under a semicolon headline.
    ("qingdao fire vs hormuz strikes",
     "US Destroys Five Iranian Tankers; Iran Strikes 10 Ships Near Hormuz",
     "Cargo Ship Fire at Chinese Port Kills 25, Injures Five",
     BENCH_0910, False),
    # A German state election absorbed into a US dividend promise on (trump,
    # win). The AfD story left the feed entirely.
    ("us dividend vs german state election",
     "Trump Promises $5,000 Dividend to Americans if Republicans Win Midterms",
     "German Far-Right AfD Wins Saxony-Anhalt; Merz Under Pressure",
     BENCH_0910, False),
    ("us dividend vs iran war forecast",
     "Trump Promises $5,000 Dividend to Americans if Republicans Win Midterms",
     "Trump Predicts Iran War Ends After Midterms; Tehran Ready to Escalate",
     BENCH_0910, False),
    ("oil forecast vs dividend pledge",
     "Trump Predicts Oil Prices Will Fall After Midterm Elections",
     "Trump Pledges $5,000 Payments to Adults if GOP Wins",
     BENCH_0910, False),
    ("oil forecast vs oil production boast",
     "Trump Predicts Oil Prices Will Fall After Midterm Elections",
     "Trump Touts US as Top Oil Producer After Venezuela Deal",
     BENCH_0910, False),
    # The one the run got right, and the one this must not break.
    ("kirk anniversary, genuinely one story",
     "Turning Point USA Snubs RNC Convention on Charlie Kirk Anniversary",
     "Trump Honors Charlie Kirk on Assassination Anniversary",
     BENCH_0910, True),
    # Two unrelated cases on one docket day: the only shared vocabulary is the
    # court and the word `plea`.
    ("two supreme court pleas, one day",
     "Supreme Court Declines Plea for Mandatory Ethanol Labeling at Pump",
     "Supreme Court Rejects Uzma Khan's Plea for Early Contempt Hearing",
     [], False),
    # A fixed institution counted twice. Six false merges over 30 printed days
    # came from `white` plus `house`.
    ("white house is one phrase, not two stems",
     "Trump Asks Supreme Court to Allow White House Ballroom Construction",
     "White House Press Secretary Karoline Leavitt Resigns to Spend Time",
     [], False),
    ("prime minister is one phrase, not two stems",
     "Young Scots Urge Prime Minister to Rethink Under-16 Social Media Ban",
     "New Zealand Prime Minister Luxon Survives Second Leadership Challenge",
     [], False),
    # ... and the phrase rule must not eat a real merge whose shared phrase is
    # only part of the evidence.
    ("saudi arabia collapses, defense pact still carries it",
     "Saudi Arabia, Turkey, Pakistan Sign Mecca Joint Defense Pact",
     "Saudi Arabia, Turkey, Pakistan Sign NATO-Style Defense Pact",
     [], True),
    # Recall backstop: a story split three ways pushes its own vocabulary to
    # ambient, and only raw headline overlap can still see the duplicate.
    ("indonesia quake, near-identical headlines",
     "Indonesia Earthquake Kills 51, Displaces Thousands on Flores Island",
     "Indonesia Magnitude 7.7 Earthquake Kills 51, Displaces Thousands on Flores",
     ["Indonesia Earthquake Toll Rises as Rescuers Reach Flores Villages",
      "Indonesia Earthquake Survivors Await Aid on Flores",
      "Indonesia Earthquake Kills 51, Displaces Thousands on Flores Island",
      "Indonesia Magnitude 7.7 Earthquake Kills 51, Displaces Thousands on Flores"],
     True),
]


# Surface words that must resolve to one anchor. Asserted as PAIRS OF WORDS,
# not as key spellings: _DEMONYM is keyed on stems, and a key that is already a
# stem can be stemmed again, so checking "is this key what the tokenizer emits"
# misreads `chines`, `japanes`, `nepales`, `sudanes` and `vietnames` as broken
# when they are exactly right. Only `israeli` really was dead ("Israeli" stems
# to `isra`), and it cost the merge gate every Israel pair.
DEMONYM_PAIRS = [
    ("Israeli Settlements Sanctioned", "Israel Orders Closure", "Israeli/Israel"),
    ("Chinese Port Fire Kills 25", "China Halts Shipyard Work", "Chinese/China"),
    ("Japanese Yen Slides", "Japan Raises Rates", "Japanese/Japan"),
    ("Nepalese Rescuers Reach Village", "Nepal Landslide Toll Rises", "Nepalese/Nepal"),
    ("Russian Drones Hit Kyiv", "Russia Denies Strike", "Russian/Russia"),
    ("Ukrainian Forces Advance", "Ukraine Signs Deal", "Ukrainian/Ukraine"),
    ("Iranian Tankers Struck", "Iran Vows Response", "Iranian/Iran"),
    ("German Coalition Talks Stall", "Germany Calls Election", "German/Germany"),
]


def check_demonyms() -> int:
    """A demonym and its country must resolve to one anchor.

    The map is applied to STEMMED tokens, so a key written as an ordinary word
    is dead on arrival, and dead silently: the gate simply stops seeing that
    two headlines are about the same country. On 2026-09-10 "Nations Impose
    Sanctions on Israeli Settlements" and "Israel Orders UK to Close East
    Jerusalem Consulate" shared ZERO stems, because "Israeli" reaches the
    lookup as `isra`.
    """
    failed = 0
    for a, b, what in DEMONYM_PAIRS:
        if not (specific_stems(a) & specific_stems(b)):
            print(f"  [FAIL] {what} do not share a stem: "
                  f"{sorted(specific_stems(a))} vs {sorted(specific_stems(b))}")
            failed += 1
    if not failed:
        print(f"  [ok  ] {len(DEMONYM_PAIRS)} demonym/country pairs resolve "
              f"to one anchor")
    print()
    return failed


def check_bench() -> int:
    failed = 0
    for name, a, b, bench, want in BENCH_CASES:
        amb = ambient_stems(bench)
        got, why = should_merge(
            {"title": a, "first_published": T0},
            {"title": b, "first_published": T1}, ambient=amb)
        mark = "ok  " if got == want else "FAIL"
        if got != want:
            failed += 1
        verb = "merge" if want else "keep apart"
        print(f"  [{mark}] {name:<44} want {verb:<10} got "
              f"{'merge' if got else 'keep apart':<10} {why}")
    print(f"\n{len(BENCH_CASES) - failed}/{len(BENCH_CASES)} bench-conditioned "
          f"fixtures correct\n")
    return failed


def check_coherence() -> int:
    failed = 0
    for case in COHERENCE:
        name, titles, want = case[0], case[1], case[2]
        head = case[3] if len(case) > 3 else ""
        idx, vocab = incoherent_members(titles, head)
        got = set(idx)
        if len(vocab) < MODAL_MIN_STEMS:
            got = set()
        mark = "ok  " if got == want else "FAIL"
        if got != want:
            failed += 1
        print(f"  [{mark}] {name:<32} want {sorted(want)} got {sorted(got)} "
              f"vocab={sorted(vocab)[:5]}")
    print(f"\n{len(COHERENCE) - failed}/{len(COHERENCE)} coherence fixtures correct")
    return failed


# rev 85, P1-5. The Putin card of 2026-10-01, from its own members. The
# headline pass could not touch it: ten Kanye headlines out of 33 made "kanye"
# modal and the pass reported "no core". The entity pass anchors on the card's
# headline instead, and must cut the concert story while keeping every member
# about the warning, including one whose headline never says "Putin".
PUTIN_TITLE = "Putin Warns Russia Will Use All Weapons if Directly Attacked"
PUTIN_MEMBERS = [
    ("Putin Says Russia Will Consider Using Full Range of Weapons in Its Arsenal if Kaliningrad Is Threatened",
     "He also said it was impossible to be sure that weapons of mass destruction would never be used, President Vladimir Putin told the Valdai forum."),
    ("Putin says 'all weapons at disposal' if there's an attack on Russia",
     "The president said it was a warning if any countries were considering an attack on Russia, Vladimir Putin told the Valdai Discussion Club."),
    ("Bulgarian PM Warns Putin Holds a 'Nuclear Trump Card'",
     "Responding to Russian threats to use nuclear weapons in defense of Kaliningrad, Mark Rutte condemned Moscow's rhetoric and said NATO would remain undeterred."),
    ("Russia issues threat over Kaliningrad",
     "Russia has warned that an attack on Kaliningrad would be met with every weapon, the Kremlin said after Putin spoke."),
    ("Kanye West's 2 stadium concerts in Russia officially canceled",
     "US rapper had been scheduled to perform at St. Petersburg's Gazprom Arena on Oct. 10-11."),
    ("Kanye West's Russia shows officially cancelled after weeks of uncertainty",
     "Chaos has surrounded the St Petersburg shows since the Gazprom Arena said it had not agreed to host the rapper."),
    ("Kanye West's Russian concerts have been cancelled, organisers say",
     "The organisers, Say Agency, did not give a reason for the cancellation at Gazprom Arena."),
    ("Russian police investigate organizer of canceled Kanye West concerts",
     "Police are looking into possible fraud involving Moscow-based Say Agency, which was organizing concerts in Russia for rapper Kanye West, also known as Ye."),
]
PUTIN_CUT = {4, 5, 6, 7}

# Control: an alliance is the subject of the stories that name it. Treating
# NATO as broad geography cut fifteen of thirty-seven members of the NATO
# warning card in the first draft of this pass.
NATO_TITLE = "Russia Issues Nuclear Warning to NATO; EU Commissioner Cites Article 5"
NATO_MEMBERS = [
    ("Russia sends nuclear warning to NATO as tensions rise in the Baltic",
     "Russia sent a document to NATO stating its readiness to use its arsenal if the alliance isolates Kaliningrad, the Kremlin said."),
    ("NATO responds to Russia's nuclear threats",
     "NATO Secretary General Mark Rutte said the alliance would defend every inch of NATO territory."),
    ("No imminent threat to NATO territory from Russia, Rutte says",
     "NATO chief Mark Rutte told Euronews there was no imminent threat to NATO territory."),
    ("EU commissioner says strike on arms factory should trigger Article 5",
     "EU Defence Commissioner Andrius Kubilius said a Russian strike on a European arms factory should trigger Article 5 of the NATO treaty."),
    ("Lithuania calls for calm over Kaliningrad",
     "Lithuanian President Gitanas Nauseda said NATO was ready to defend the Baltic states."),
]


def check_entity_coherence() -> int:
    failed = 0
    out, bag = entity_outliers(PUTIN_MEMBERS, PUTIN_TITLE)
    ok = set(out) == PUTIN_CUT
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] Putin card: the Kanye concert members "
          f"are cut, the warning kept; want {sorted(PUTIN_CUT)} got {sorted(out)} "
          f"bag={sorted(bag)[:6]}")
    out, bag = entity_outliers(NATO_MEMBERS, NATO_TITLE)
    ok = not out
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] NATO card: nothing cut when every member "
          f"names the alliance; got {sorted(out)}")
    # The card text the coherence pass leaves behind: the summary is kept (no
    # model call) and the card repair cuts what only the removed members said.
    from editorial.derived_grounding import repair_card
    summary = ("Russian President Vladimir Putin stated that Russia would use all "
               "weapons at its disposal if attacked. Putin specified this could mean "
               "Kaliningrad. Separately, two sold-out concerts by Kanye West in St. "
               "Petersburg, scheduled for October 10 and 11, were officially canceled. "
               "Gazprom Arena stated it never signed a rental agreement with the "
               "promoter, Say Agency. NATO Secretary General Mark Rutte condemned "
               "Russia's nuclear rhetoric.")
    kept = "\n".join(f"{t}\n{s}" for i, (t, s) in enumerate(PUTIN_MEMBERS)
                     if i not in PUTIN_CUT)
    removed = "\n".join(f"{t}\n{s}" for i, (t, s) in enumerate(PUTIN_MEMBERS)
                        if i in PUTIN_CUT)
    # No topic-shift opener this time: the removed members alone must carry it.
    plain = summary.replace("Separately, two", "Two")
    text, cuts = repair_card(plain, None, title=PUTIN_TITLE,
                             removed_text=removed, kept_text=kept)
    ok = "Kanye" not in text and "Gazprom" not in text and "Rutte" in text \
        and "Kaliningrad" in text and "Valdai" not in [c.sentence for c in cuts]
    text2, _ = repair_card(summary, None, title=PUTIN_TITLE)
    ok = ok and "Kanye" not in text2 and "Gazprom" not in text2
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] the card repair cuts the concert "
          f"paragraph and keeps the rest ({[c.reason for c in cuts]})")
    print()
    return failed


# 2026-12-27: a cricket Test card carried eight reports of a New Zealand
# wildfire that shared only "New Zealand" with it. Synthetic one-line
# headlines (no publisher prose); the shape is the one that shipped: a cricket
# core whose modal headline vocabulary holds the country, and a second event
# whose reports agree with each other on words the core never uses.
CRICKET_TITLE = "New Zealand on top on day two as Australia's batting falters in Melbourne"
CRICKET_CORE = [
    "Australia 81-3 at stumps after rain in third New Zealand Test",
    "Rain cuts short day one of the Boxing Day Test against New Zealand",
    "New Zealand bowlers take three wickets as rain halts third Test",
    "Australia 195-7 at lunch on day two of the New Zealand Test",
    "Seamer takes 100th Test wicket as New Zealand press in Melbourne",
    "Australia openers fall early in rain-hit New Zealand Test",
    "New Zealand 28-0 at tea in reply in third Test",
    "Captain's 58 steadies Australia against New Zealand in Test",
    "Pitch invaders delay play during rain break in New Zealand Test",
    "Australia slump against New Zealand pace attack in third Test",
    "New Zealand seamer matches national record in Boxing Day Test",
    "Rain returns as New Zealand chase lead in third Test",
]
CRICKET_FIRE = [
    "New Zealand wildfire destroys homes, hundreds evacuated on Christmas",
    "New Zealand Christmas wildfire razes homes, displaces hundreds",
    "Wildfire in New Zealand destroys homes as hundreds flee on Christmas",
    "New Zealand wildfire forces hundreds to evacuate, homes destroyed",
]


def check_rival_event() -> int:
    """A place name alone cannot keep a second event in a cluster."""
    failed = 0
    members = [(t, "") for t in CRICKET_CORE + CRICKET_FIRE]
    idx, _be, status, _v = coherence_cuts(members, CRICKET_TITLE)
    want = set(range(len(CRICKET_CORE), len(members)))
    ok = status == "checked" and set(idx) == want
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] cricket card: the wildfire reports that "
          f"share only 'New Zealand' are cut, every cricket report kept; "
          f"want {sorted(want)} got {sorted(idx)}")
    # The same day without the wildfire: nothing to cut.
    idx, _be, _st, _v = coherence_cuts([(t, "") for t in CRICKET_CORE], CRICKET_TITLE)
    ok = not idx
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] cricket card alone: nothing cut; got {sorted(idx)}")
    # A genuine story whose members share the country AND event words stays
    # together, even when some reports name only the country and the event.
    fire_title = "Wildfire near Christchurch destroys homes in New Zealand"
    fire = [(t, "") for t in CRICKET_FIRE + [
        "New Zealand firefighters battle Christchurch wildfire overnight",
        "Hundreds return home after New Zealand wildfire contained",
        "Christchurch wildfire: New Zealand sends more firefighters",
        "New Zealand counts cost of Christmas wildfire",
    ]]
    idx, _be, _st, _v = coherence_cuts(fire, fire_title)
    ok = not idx
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] wildfire card: reports sharing the "
          f"country and the event stay together; got {sorted(idx)}")
    # One report that shares only the country is NOT cut: a lone report cannot
    # show a second event, and the same story told in other words looks the
    # same ("Inside the riots threatening Israel's new government" beside
    # reports of violent pro-Netanyahu protests, 2026-12-27).
    lone = [(t, "") for t in CRICKET_CORE + [CRICKET_FIRE[0]]]
    idx, _be, _st, _v = coherence_cuts(lone, CRICKET_TITLE)
    ok = not idx
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] a lone country-only member stays; got {sorted(idx)}")
    # A rival group that names the core's own people is a reaction to the core
    # event, not a second event, and stays (four reports of Cuba's president
    # answering a US warship story, 2026-12-27).
    navy_title = "US Navy warship seen off Cuba as Democrats press Trump"
    navy = [(t, s) for t, s in [
        ("Navy warship spotted off Cuba coast", "The vessel was seen by residents while Trump spoke in Washington."),
        ("Democrats urge Trump to recall Navy warship from Cuba", "Lawmakers wrote to Trump on Friday."),
        ("Pentagon confirms Navy warship near Cuba", "The Navy said the destroyer was on a routine patrol, and Trump declined to comment."),
        ("Trump says Navy warship off Cuba is a warning", "Trump told reporters the Navy would stay."),
        ("Navy warship holds position off Cuba", "Officials said the Navy ship remained offshore."),
        ("Navy warship off Cuba draws crowds on the seafront", "Residents filmed the Navy ship as Trump spoke."),
        ("Democrats demand briefing on Navy warship near Cuba", "They asked the Navy and Trump for answers."),
        ("Second Navy warship heads toward Cuba", "The Navy confirmed the move on Sunday."),
        ("Trump defends Navy warship deployment to Cuba", "Trump said the Navy was within its rights."),
        ("Senate Democrats question Navy warship mission off Cuba", "They wrote to the Navy secretary."),
        ("Navy warship off Cuba visible from Havana", "The Navy did not say how long it would stay, Trump said."),
        ("Cuba president vows no surrender to aggression", "The president said Cuba would resist Trump and the Navy."),
        ("Cuba president: no surrender to aggression", "He answered Trump in a speech on Saturday."),
        ("Cuba leader says country will not surrender to aggression", "The speech replied to Trump directly."),
        ("Cuba leader rejects aggression, will not surrender", "He answered Trump at a rally."),
    ]]
    idx, _be, _st, _v = coherence_cuts(navy, navy_title)
    ok = not idx
    failed += 0 if ok else 1
    print(f"  [{'ok  ' if ok else 'FAIL'}] a reaction naming the core's people stays; "
          f"got {sorted(idx)}")
    print()
    return failed


def main() -> int:
    failed = 0
    for name, a, b, ta, tb, mast, want in CASES:
        got, why = should_merge(
            {"title": a, "first_published": ta, "mastheads": set(mast)},
            {"title": b, "first_published": tb, "mastheads": set(mast)})
        mark = "ok  " if got == want else "FAIL"
        if got != want:
            failed += 1
        verb = "merge" if want else "keep apart"
        print(f"  [{mark}] {name:<32} want {verb:<10} got "
              f"{'merge' if got else 'keep apart':<10} {why}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} merge fixtures correct\n")
    failed += check_demonyms()
    failed += check_bench()
    failed += check_coherence()
    failed += check_entity_coherence()
    failed += check_rival_event()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
