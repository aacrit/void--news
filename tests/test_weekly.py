#!/usr/bin/env python3
"""Gates for void --weekly. Pure: no DB, no LLM key, no network.

The weekly had ZERO tests before this file, and not through neglect:
`weekly_digest_generator` imports `utils.supabase_client`, which raises
`EnvironmentError` without `VOID_SQLITE_PATH`, so the module could not be
imported in CI at all. `pipeline/briefing/weekly_parse.py` exists to break that
wall; this suite exercises it directly.

Three tiers, in the order the real defects were found:

  1. Pure functions      — the headline guard and the week/issue math.
  2. Static cross-file   — two source files that must agree, compared as text.
  3. Committed artifact  — what the published snapshot actually contains.

Tier 2 is where the shipped bugs live. `cover_timelines` and `cover_numbers`
ship to browsers as unparsed JSON strings today purely because the exporter's
list and the frontend reader's list drifted apart, and nothing compared them.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

from briefing.weekly_parse import (  # noqa: E402
    MAX_HEADLINE_CHARS,
    banned_terms,
    clean_headline,
    drop_terms,
    enforce,
    enforce_recap,
    retry_suffix,
    strip_dashes,
    looks_like_headline,
    parse_essay,
    parse_recap,
    weekly_window,
)
from briefing.weekly_parse import build_weekly_row  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
WEEKLY_JSON = ROOT / "frontend" / "public" / "data" / "weekly.json"
ISSUES_JSON = ROOT / "frontend" / "build-data" / "weekly-issues.json"
EXPORT_PY = ROOT / "pipeline" / "export_static.py"
READER_TS = ROOT / "frontend" / "app" / "lib" / "supabase.ts"

_failures = []


def check(name, ok, detail=""):
    print(f"  [{'ok' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


# ---------------------------------------------------------------------------
# W-T01  The headline guard
# ---------------------------------------------------------------------------
def test_headline_guard():
    print("\nW-T01  headline guard")

    r = parse_essay("Arctic Sovereignty, Contested Control\n\nOn Friday the deal landed.")
    check("normal essay splits", r["headline"] == "Arctic Sovereignty, Contested Control"
          and r["text"] == "On Friday the deal landed.")

    # The live defect, verbatim. Issue #26 set this 698-character paragraph as a
    # display-size red <h2> and as coverline #1, and the essay lost its lede.
    fx = json.loads((FIXTURES / "weekly_issue26_headline_defect.json").read_text())
    bad = fx["defect_headline_line"]
    r = parse_essay(bad + "\n\n" + fx["following_body"])
    check("issue-26 paragraph is not a headline", r["headline"] == "",
          f"{len(bad)} chars, {len(bad.split())} words")
    check("issue-26 lede survives in the body", r["text"].startswith(bad[:60]),
          "the paragraph must stay in the essay, not be eaten")

    long_ok = "Denmark and Greenland Affirm Sovereignty After US Arctic Security Deal"
    r = parse_essay(long_ok + "\n\nBody follows here.")
    check("a real 69-char headline survives", r["headline"] == long_ok)

    r = parse_essay("Rates rose. The Bank held.\n\nBody follows here.")
    check("interior sentence boundary rejected", r["headline"] == "")

    check("trailing period allowed", looks_like_headline("The Bank held."))
    check("empty line rejected", not looks_like_headline("   "))
    check("over char cap rejected", not looks_like_headline("x" * (MAX_HEADLINE_CHARS + 1)))

    check("HEADLINE: label stripped", clean_headline("HEADLINE: Foo") == "Foo")
    check("'Headline inflation' survives", clean_headline("Headline inflation") == "Headline inflation")

    r = parse_essay("Title\n\nBody.\n\nNUMBERS\n15 million | crossed the border\n$4.2bn | annual cost",
                    want_numbers=True)
    check("NUMBERS block parses", r["numbers"] == [
        {"stat": "15 million", "context": "crossed the border"},
        {"stat": "$4.2bn", "context": "annual cost"},
    ], str(r["numbers"]))
    check("NUMBERS stripped from body", "NUMBERS" not in r["text"])

    r = parse_essay("Title\n\nBody.\n\nNUMBERS\n15 million | crossed", want_numbers=False)
    check("NUMBERS left alone when not wanted", "NUMBERS" in r["text"])

    r = parse_recap("###\n" + bad + "\nAnd the rest of the brief.")
    check("parse_recap rejects a paragraph headline", r["stories"][0]["headline"] == "")

    r = parse_recap("###\nBank of Japan Raises Rate\nThe BOJ moved to 1.25 percent.")
    check("parse_recap keeps a real headline",
          r["stories"][0]["headline"] == "Bank of Japan Raises Rate")


# ---------------------------------------------------------------------------
# W-T02  Week window and issue number
# ---------------------------------------------------------------------------
def test_weekly_window():
    print("\nW-T02  week window")
    from datetime import datetime, timezone

    # The real cron moment: Monday 2026-09-21 12:00 UTC.
    now = datetime(2026, 9, 21, 12, 0, tzinfo=timezone.utc)

    start, end, issue = weekly_window(now, 0)
    check("offset 0 starts on a Monday", start.weekday() == 0, start.strftime("%Y-%m-%d %a"))
    check("offset 0 is the COMPLETED week", start.strftime("%Y-%m-%d") == "2026-09-14",
          f"got {start:%Y-%m-%d} (the week that just ended, not the one starting today)")
    check("span is exactly 6 days", (end.date() - start.date()).days == 6)
    check("offset 0 yields issue 26", issue == 26, f"got {issue}")

    s1, _, i1 = weekly_window(now, 1)
    check("offset 1 is 7 days earlier", (start.date() - s1.date()).days == 7)
    check("offset 1 decrements the issue", i1 == issue - 1, f"got {i1}")

    sm1, _, im1 = weekly_window(now, -1)
    check("offset -1 is the current week", (sm1.date() - start.date()).days == 7)
    check("offset -1 increments the issue", im1 == issue + 1, f"got {im1}")

    # Saturday 2026-09-19, the moment Issue #26 was actually generated. Offset
    # -1 is what a mid-week refresh must use to reach the in-progress week.
    sat = datetime(2026, 9, 19, 23, 26, tzinfo=timezone.utc)
    s, _, i = weekly_window(sat, -1)
    check("Saturday + offset -1 reaches issue 26",
          s.strftime("%Y-%m-%d") == "2026-09-14" and i == 26, f"{s:%Y-%m-%d} #{i}")

    # Every Monday in a year must resolve to a Monday start. A sign or rounding
    # slip shows up here and nowhere else until production.
    from datetime import timedelta
    bad = [d for d in (datetime(2026, 1, 5, 12, tzinfo=timezone.utc) + timedelta(weeks=w)
                       for w in range(52))
           if weekly_window(d, 0)[0].weekday() != 0]
    check("52 Mondays all resolve to a Monday start", not bad, f"{len(bad)} bad")

    # ── Sunday, the publication day ─────────────────────────────────────────
    # Void Weekly ships Sunday evening and the issue covers the week the reader
    # has just lived through. `weekday() + 1` walks back to the PREVIOUS Sunday
    # from every day INCLUDING Sunday, which on publication day would skip the
    # week that is closing as the issue goes out; `% 7` sends Sunday to zero
    # and leaves every other weekday untouched.
    sun = datetime(2026, 9, 20, 18, 0, tzinfo=timezone.utc)
    s0, e0, i0 = weekly_window(sun, 0)
    check("Sunday closes its own week",
          s0.strftime("%Y-%m-%d") == "2026-09-14" and e0.strftime("%Y-%m-%d") == "2026-09-20",
          f"{s0:%Y-%m-%d} to {e0:%Y-%m-%d}")
    check("the launch Sunday is issue 26", i0 == 26, f"got {i0}")
    check("the week ends on the Sunday it publishes", e0.weekday() == 6)

    # And no other weekday moved. Saturday must still reach back a full week,
    # or a mid-week dispatch would silently publish a partial one as complete.
    for day, name in ((19, "Saturday"), (21, "Monday"), (17, "Thursday")):
        d = datetime(2026, 9, day, 18, 0, tzinfo=timezone.utc)
        st, en, _ = weekly_window(d, 0)
        check(f"{name} still resolves to a completed week",
              en.date() < d.date() and st.weekday() == 0,
              f"{st:%Y-%m-%d} to {en:%Y-%m-%d}")

    # Every Sunday of a year lands on a Monday start and a Sunday end.
    bad_sun = [d for d in (datetime(2026, 1, 4, 18, tzinfo=timezone.utc) + timedelta(weeks=w)
                           for w in range(52))
               if weekly_window(d, 0)[0].weekday() != 0
               or weekly_window(d, 0)[1].date() != d.date()]
    check("52 Sundays each close their own week", not bad_sun, f"{len(bad_sun)} bad")


# ---------------------------------------------------------------------------
# W-T03  Export and reader must parse the same JSON fields
# ---------------------------------------------------------------------------
def _weekly_pjson_fields():
    src = EXPORT_PY.read_text()
    block = src[src.index('if want("weekly")'):]
    block = block[:block.index("wj(PUBLIC_DIR")]
    m = re.search(r"for k in \(([^)]*)\):\s*\n\s*if k in weekly", block, re.S)
    return set(re.findall(r'"([^"]+)"', m.group(1))) if m else set()


def _reader_json_fields():
    src = READER_TS.read_text()
    block = src[src.index("export async function fetchWeeklyDigest"):]
    m = re.search(r"const jsonFields = \[([^\]]*)\]", block, re.S)
    return set(re.findall(r"'([^']+)'", m.group(1))) if m else set()


VERIFY_PY = ROOT / "scripts" / "verify_sections.py"


def test_constant_parity():
    """verify_sections runs against the live site and cannot import the repo,
    so it carries its own copy of MAX_HEADLINE_CHARS. Copies drift."""
    m = re.search(r"^MAX_HEADLINE_CHARS = (\d+)", VERIFY_PY.read_text(), re.M)
    check("verify_sections declares MAX_HEADLINE_CHARS", bool(m))
    if m:
        check("the two MAX_HEADLINE_CHARS agree", int(m.group(1)) == MAX_HEADLINE_CHARS,
              f"verify_sections {m.group(1)} vs weekly_parse {MAX_HEADLINE_CHARS}")


def test_export_reader_parity():
    print("\nW-T03  export/reader JSON-field parity")
    test_constant_parity()
    exp, rdr = _weekly_pjson_fields(), _reader_json_fields()
    check("exporter field list found", bool(exp), f"{len(exp)} fields")
    check("reader field list found", bool(rdr), f"{len(rdr)} fields")
    check("the two lists are identical", exp == rdr,
          f"exporter-only={sorted(exp - rdr)} reader-only={sorted(rdr - exp)}")


# ---------------------------------------------------------------------------
# W-T04  The committed snapshot
# ---------------------------------------------------------------------------
LICENSED_IMAGE_HOSTS = (
    "upload.wikimedia.org", "thumb.wikimedia.org",
    "images.unsplash.com", "images.pexels.com",
)


def test_committed_snapshot():
    print("\nW-T04  committed weekly.json")
    if not WEEKLY_JSON.exists():
        check("weekly.json exists", False, str(WEEKLY_JSON))
        return
    d = json.loads(WEEKLY_JSON.read_text())

    from datetime import date
    start = date.fromisoformat(str(d["week_start"])[:10])
    check("week_start is a Monday", start.weekday() == 0, str(start))

    _, _, expected = weekly_window(
        __import__("datetime").datetime.combine(
            start, __import__("datetime").time(12),
            tzinfo=__import__("datetime").timezone.utc) +
        __import__("datetime").timedelta(days=7))
    check("issue_number matches the epoch formula", d["issue_number"] == expected,
          f"snapshot #{d['issue_number']} vs computed #{expected}")

    # The fact-1 lock at the data layer: no cover headline may be a paragraph.
    over = [(i, len(c.get("headline") or ""))
            for i, c in enumerate(d.get("cover_text") or [])
            if len(c.get("headline") or "") > MAX_HEADLINE_CHARS]
    check("no cover headline is a paragraph", not over,
          "; ".join(f"cover_text[{i}] is {n} chars" for i, n in over))

    # Every field the exporter parses must be structured, never a raw string.
    for k in sorted(_weekly_pjson_fields()):
        if k in d and d[k] is not None:
            check(f"{k} is parsed, not a string", not isinstance(d[k], str),
                  "" if not isinstance(d[k], str) else "shipped as a raw JSON string")

    # The cover image is Void's to publish, or there is none. A publisher's
    # og:image is usually a wire photograph and grants nothing to whoever
    # scrapes it; issue #26 shipped an AFP TOPSHOT off a Nigerian CDN.
    cover = str(d.get("cover_image_url") or "")
    if cover:
        check("cover image is freely licensed",
              any(h in cover for h in LICENSED_IMAGE_HOSTS)
              and d.get("cover_image_source") != "og_image",
              f"{d.get('cover_image_source')}: {cover[:70]}")
    else:
        check("cover image absent (acceptable)", True, "better than an unlicensed one")



# ---------------------------------------------------------------------------
# W-T05  The persistence contract
# ---------------------------------------------------------------------------
def test_build_weekly_row():
    print("\nW-T05  build_weekly_row")
    fx = json.loads((FIXTURES / "weekly_inputs.json").read_text())
    row = build_weekly_row(**{k: v for k, v in fx.items() if not k.startswith("_")})

    # The headline defect: these two departments were generated every week and
    # the row had only a comment where the write should have been.
    depts = json.loads(row["departments"])
    check("departments persisted", len(depts) == 2, f"{len(depts)} department(s)")
    check("departments are ordered tech then sports",
          [d["slug"] for d in depts] == ["tech", "sports"], str([d["slug"] for d in depts]))
    check("every department is complete",
          all(d.get("slug") and d.get("label") and d.get("headline") and d.get("text")
              for d in depts))

    ops = json.loads(row["opinions"])
    check("all five opinions persisted", len(ops) == 5, f"{len(ops)}")
    check("every opinion carries a lean", all(o.get("lean") for o in ops))

    paired = [o for o in ops if o.get("paired")]
    check("exactly two opinions are paired", len(paired) == 2, f"{len(paired)}")
    check("the paired two share one pair_id",
          len({o.get("pair_id") for o in paired}) == 1,
          str([o.get("pair_id") for o in paired]))
    check("the paired two argue opposite sides",
          {o["lean"] for o in paired} == {"left", "right"},
          str(sorted(o["lean"] for o in paired)))
    check("the paired two argue the SAME story",
          len({o.get("cluster_id") for o in paired}) == 1)

    # The legacy buckets must be a PARTITION of the flat array. This is the
    # assertion that catches a refactor silently dropping an essay — which is
    # exactly what the page did: it read [0] of each of three buckets, and the
    # two extra center essays were never rendered by anything.
    buckets = []
    for k in ("opinion_left", "opinion_center", "opinion_right"):
        buckets.extend(json.loads(row[k]))
    check("buckets and flat array have the same count",
          len(buckets) == len(ops), f"{len(buckets)} vs {len(ops)}")
    key = lambda o: (o.get("position"), o.get("headline"))
    check("buckets are a partition of the flat array",
          sorted(map(key, buckets)) == sorted(map(key, ops)))

    # Everything the exporter parses must be valid JSON coming out of here.
    for k in sorted(_weekly_pjson_fields()):
        if k in row and row[k] is not None:
            try:
                json.loads(row[k])
                ok, why = True, ""
            except (TypeError, ValueError) as e:
                ok, why = False, str(e)
            check(f"row[{k}] is valid JSON", ok, why)

    # No cover headline may be a paragraph, at the moment of writing.
    covers = json.loads(row["cover_text"])
    check("no cover headline written as a paragraph",
          all(len(c.get("headline") or "") <= MAX_HEADLINE_CHARS for c in covers))

    check("audio_script is still written to the DB", row["audio_script"] is not None,
          "the exporter drops it from the browser payload, not from storage")



# ---------------------------------------------------------------------------
# W-T06  CSS class parity
# ---------------------------------------------------------------------------
WEEKLY_CSS = ROOT / "frontend" / "app" / "styles" / "weekly.css"
WEEKLY_TSX = ROOT / "frontend" / "app" / "weekly"

# Nothing is exempt. The extractor reads template literals inside className, so
# a state class applied conditionally is still seen at its use site; if this
# ever needs an entry, the class is probably dead.
# The only two classes the extractor genuinely cannot see: they are built as
# `wk-opinion--${side}`, so the name never appears whole in the source. Every
# other state class is written out inside a template literal and IS seen, which
# is why this list is two entries and not thirty.
_COMPOSED = {"wk-opinion--left", "wk-opinion--right"}
def _css_classes():
    return set(re.findall(r"\.(wk-[A-Za-z0-9_-]+)", WEEKLY_CSS.read_text()))


def _class_expressions(src):
    """Yield the text of every className={...} / className="..." expression.

    Only className is read. A bare "wk-..." string literal elsewhere in the
    file is an element id or an aria-labelledby target — a jump anchor, which
    needs no CSS rule — and counting those as classes made the gate demand
    rules for things like wk-bias-heading.
    """
    for m in re.finditer(r"className=", src):
        i = m.end()
        if src[i] == '"':
            j = src.index('"', i + 1)
            yield src[i + 1:j]
        elif src[i] == "{":
            depth, j = 0, i
            while j < len(src):
                if src[j] == "{":
                    depth += 1
                elif src[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            yield src[i + 1:j]


def _markup_classes():
    used = set()
    for f in sorted(WEEKLY_TSX.rglob("*.tsx")):
        for expr in _class_expressions(f.read_text()):
            used.update(re.findall(r"wk-[A-Za-z0-9_-]*[A-Za-z0-9]", expr))
    return used


def test_class_parity():
    """Catch both halves of the dead-code problem in one comparison.

    Before this gate, 44 of 142 `.wk-` classes had CSS and no markup (~400
    lines: a masthead, a timeline UI and an inline audio player, all deleted
    with their components left behind) while all 8 `.wk-contested__*` classes
    had markup and NO CSS — a section that would have rendered unstyled had its
    data ever existed. Nothing compared the two lists, so neither was noticed.
    """
    print("\nW-T06  CSS class parity")
    css, markup = _css_classes(), _markup_classes()
    undefined = sorted(markup - css)
    unused = sorted(css - markup - _COMPOSED)
    check("every class in the markup has a rule", not undefined,
          ", ".join(undefined))
    check("every rule in weekly.css has markup", not unused,
          ", ".join(unused))


# ---------------------------------------------------------------------------
# W-T09  The editorial spec is enforced, not merely stated
# ---------------------------------------------------------------------------
def test_image_captions():
    """W-T12  no published image is unlabelled, and none is off-Commons.

    The weekly illustrates with FILE photography: a picture of the subject,
    not of the event. That is honest only while the page says which it is.
    Vol. I, No. 1 shipped a photograph of a US-Japan air formation over the
    Pacific on a North Korean missile-test brief, correctly licensed, matched
    on the word "missile", with nothing naming it. A reader has no way to tell
    that from event coverage.

    Also enforces the rev 60 decision: images are hotlinked from Wikimedia,
    never re-hosted and never scraped from a publisher, so anything served
    from another origin is a defect however good it looks.
    """
    print("\nW-T12  image captions and provenance")
    snap = ROOT / "frontend/public/data/weekly.json"
    if not snap.exists():
        check("weekly.json present", False)
        return
    d = json.loads(snap.read_text())

    def col(k):
        v = d.get(k)
        if isinstance(v, str):
            try:
                return json.loads(v)
            except ValueError:
                return []
        return v or []

    imgs = []
    for key in ("cover_text", "departments", "recap_stories"):
        for i, x in enumerate(col(key)):
            if isinstance(x, dict) and x.get("image_url"):
                imgs.append((f"{key}[{i}]", x))

    # THE COVER IS A TOP-LEVEL FIELD, and was outside this check for the same
    # reason it was outside the backfill: `cover_image_url` does not live in
    # `cover_text`. The largest picture in the issue was the one nothing
    # looked at. Normalised into the same shape so it is held to the same
    # three rules.
    if d.get("cover_image_url"):
        imgs.append(("cover", {
            "image_url": d.get("cover_image_url"),
            "image_caption": d.get("cover_image_caption"),
            "image_attribution": d.get("cover_image_attribution"),
        }))

    uncaptioned = [n for n, x in imgs if not (x.get("image_caption") or "").strip()]
    check("every published image names what it is", not uncaptioned,
          ", ".join(uncaptioned) or f"{len(imgs)} image(s) checked")

    uncredited = [n for n, x in imgs if not (x.get("image_attribution") or "").strip()]
    check("every published image is credited", not uncredited,
          ", ".join(uncredited) or "all credited")

    offsite = [n for n, x in imgs
               if "wikimedia.org" not in (x.get("image_url") or "")
               and "wikipedia.org" not in (x.get("image_url") or "")]
    check("nothing is served off Wikimedia", not offsite,
          ", ".join(offsite) or "all Commons")

    multiline = [n for n, x in imgs if "\n" in (x.get("image_attribution") or "")]
    check("no credit is a multi-line blob", not multiline, ", ".join(multiline) or "all flat")


def test_enforcement():
    """Every prompt CLAIMED enforcement; one site out of six actually checked.

    COVER_SYSTEM asks for 800-1200 words and the published covers run 623 and
    700. OPINION_SYSTEM says an output containing "crucially" is REJECTED and
    four of five published opinions contain it. The check lived inside
    `_generate_weekly_opinion` alone, so five sections were measured by nobody.

    Each assertion below is a planted defect: the real published prose that
    slipped through.
    """
    print("\nW-T09  editorial enforcement")

    # The live text, verbatim from the published Issue #26 opinion columns.
    live = ('The agreement\u2019s details\u2014the extent of the U.S. military '
            'presence\u2014remain crucially undefined.')
    f = enforce(live)
    check("flags the live banned term", any("crucially" in x for x in f), str(f))
    check("flags the live em dash", any("dash" in x for x in f), str(f))

    check("word-bounded, so 'signify' is not 'significant'",
          banned_terms("signify what the signal means") == [])
    check("catches the term it is meant to catch",
          banned_terms("a significant shift") == ["significant"])

    short, long_ = "word " * 300, "word " * 1300
    check("flags a cover 300 words short",
          any("too short" in x for x in enforce(short, min_words=800, max_words=1200)))
    check("flags a cover 100 words long",
          any("too long" in x for x in enforce(long_, min_words=800, max_words=1200)))
    check("passes a cover inside its brief",
          enforce("word " * 1000, min_words=800, max_words=1200) == [])

    # The dash strip must be deterministic and must not leave debris.
    check("em dash becomes a comma",
          strip_dashes("the deal \u2014 as written \u2014 fails")
          == "the deal, as written, fails")
    check("en dash in a range becomes a hyphen",
          strip_dashes("Sep 14\u201320") == "Sep 14-20")
    check("no doubled comma left behind",
          ",," not in strip_dashes("one \u2014, two"))
    check("nothing to strip is left alone",
          strip_dashes("a well-made point.") == "a well-made point.")

    # THE SHARED KILL LIST (2026-09-21, brand audit F-03). The weekly's own
    # tuple knew the significance family and the Vox scaffolding and none of
    # the VOICE-BRAND VII slop set, so 27 of the 34 kill-list hits on the two
    # published issues were words the check had never heard of. One planted
    # case per term; the first block is the live prose, verbatim.
    planted = [
        ("underscoring", "appeared in reports from 16 sources on September 19th, underscoring the delicate balance"),
        ("underscored", "This financial commitment underscored the depth of his conviction."),
        ("underscores", "This incident underscores the vulnerability of security forces."),
        ("navigating", "He found himself navigating a highly politicized environment."),
        ("robust", "Denmark has established robust mechanisms for consultation."),
        ("nuanced", "Officials fear expressing nuanced opinions."),
        ("a testament to", "access under a treaty from the 1950s, a testament to a long-standing cooperation"),
        ("complex interplay", "The divergence highlights the complex interplay of sovereignty and strategy."),
        ("this isn't just about", "This isn't just about military bases; it's about who holds the power."),
        # The rest of the set, in the shapes the model actually produces.
        ("underscore", "The figures underscore the shortfall."),
        ("robustly", "The ministry defended the plan robustly."),
        ("navigate", "Ministers must navigate the treaty's terms."),
        ("navigated", "The council navigated the vote in a single sitting."),
        ("pivotal", "A pivotal week for the alliance."),
        ("delve", "We delve into the contract."),
        ("delves", "The report delves into the contract."),
        ("delved", "The report delved into the contract."),
        ("multifaceted", "A multifaceted dispute over sovereignty."),
        ("tapestry", "A tapestry of competing claims."),
        ("paves the way", "The vote paves the way for a treaty."),
        ("sends a clear message", "The ruling sends a clear message to the ministry."),
        ("sends a clear signal", "The ruling sends a clear signal to the ministry."),
        ("sheds light on", "The filing sheds light on the contract."),
        ("marks a significant moment", "The vote marks a significant moment for the alliance."),
        ("marks a pivotal moment", "The vote marks a pivotal moment for the alliance."),
        ("marks a key moment", "The vote marks a key moment for the alliance."),
        ("this is not just about", "This is not just about bases."),
        ("this isn\u2019t just about", "This isn\u2019t just about bases, with a curly apostrophe."),
    ]
    for term, sentence in planted:
        check(f"kill list catches {term!r}", term in banned_terms(sentence), str(banned_terms(sentence)))

    # What the list must NOT catch: a negated significance word carries a
    # fact, and the Revolutionary Guard is a proper noun the news carries
    # every week.
    check("negated significance is not a hit",
          banned_terms("Officials reported no significant damage.") == [])
    check("'Revolutionary Guard' is not a hit",
          banned_terms("The Islamic Revolutionary Guard Corps said the drill ended.") == [])

    # The two halves of the list: an adjective the sanitizer deletes ships;
    # a verb, noun or scaffolding opener nothing can delete drops the piece.
    check("a significance adjective does not drop the piece",
          drop_terms("a significant shift") == [])
    check("a slop verb drops the piece",
          drop_terms("This incident underscores the vulnerability.") == ["underscores"])
    check("scaffolding drops the piece",
          drop_terms("This isn't just about bases.") == ["this isn't just about"])

    # The retry has to NAME the findings. Stage 2's lesson was that a bare
    # "try again" returns the same defect in different words.
    suffix = retry_suffix(enforce(live))
    check("the retry names the offending term", "crucially" in suffix)
    check("the retry names the dash", "dash" in suffix)

    # THE COLUMN IS MEASURED PER ITEM, AND IN BOTH DIRECTIONS.
    # The brief check tested `n > max * 1.3` and nothing else, because running
    # long was the failure in front of it: the spec asked for 150-200 words and
    # every published brief ran ~140. Tightening it to 55-75 fixed that and
    # uncovered the opposite failure, which a one-sided test cannot see.
    # These ten counts are Vol. I, No. 1's real column. It passed clean.
    live_column = [{"summary": "word " * n} for n in
                   (60, 44, 42, 45, 47, 40, 47, 49, 47, 46)]
    f = enforce_recap(live_column, min_words=55, max_words=75)
    check("flags the nine live briefs under the floor",
          any("under 55 words" in x for x in f), str(f))
    check("names how many and how short", any("9 of 10" in x and "40" in x for x in f), str(f))

    check("a column inside the band is clean",
          enforce_recap([{"summary": "word " * 65}] * 10,
                        min_words=55, max_words=75) == [])
    check("still flags a column running long",
          any("past 75" in x for x in
              enforce_recap([{"summary": "word " * 140}] * 10,
                            min_words=55, max_words=75)))
    check("measures per item, not the concatenated column",
          enforce_recap([{"summary": "word " * 65}] * 10,
                        min_words=55, max_words=75) == [],
          "ten in-band briefs total 650 words and must not read as one long piece")
    check("a banned term anywhere in the column is named",
          any("significant" in x for x in
              enforce_recap([{"summary": "word " * 65},
                             {"summary": "a significant shift " + "word " * 60}],
                            min_words=55, max_words=75)))
    check("an empty column abstains rather than inventing a finding",
          enforce_recap([], min_words=55, max_words=75) == [])


# ---------------------------------------------------------------------------
# W-T14  A kill-list term that survives the regeneration cuts its sentence
# ---------------------------------------------------------------------------
def test_drop_path():
    """`_gen_essay` regenerated once and shipped the better attempt, whatever
    the finding. Right for a word count, wrong for "underscores the
    vulnerability": Vol. I, No. 1 shipped seven "significant" hits that the
    check had flagged, which proves once-then-ship was the leak (brand audit
    F-03). The generator cannot be imported without a DB, so the function is
    re-read as source and exec'd with the model call stubbed, the same seam
    `test_week_spread` uses."""
    print("\nW-T14  a kill-list term that survives the regeneration cuts its sentence")
    from briefing.weekly_parse import parse_essay, cut_slop_sentences
    from utils.prohibited_terms import strip_significance

    src = (ROOT / "pipeline" / "briefing" / "weekly_digest_generator.py").read_text()
    body = src[src.index("def _gen_essay"):src.index("_parse_recap = parse_recap")]
    outputs, calls = [], []

    def fake_generate(prompt, system_instruction=None, max_output_tokens=None, model=None):
        calls.append(prompt)
        return outputs[min(len(calls) - 1, len(outputs) - 1)]

    ns = {"_smart_generate_text": fake_generate, "_parse_essay": parse_essay,
          "_may_retry": lambda m: True, "strip_dashes": strip_dashes,
          "strip_significance": strip_significance, "enforce": enforce,
          "retry_suffix": retry_suffix, "drop_terms": drop_terms,
          "cut_slop_sentences": cut_slop_sentences,
          "print": lambda *a, **k: None}
    exec(compile(body, "weekly_digest_generator.py", "exec"), ns)
    gen = ns["_gen_essay"]
    spec = {"min_words": 50, "max_words": 200}
    filler = ("The council met on Tuesday and voted. " * 12).strip()
    clean = "A headline for the piece\n\n" + filler
    slop = ("A headline for the piece\n\n" + filler
            + " This incident underscores the vulnerability of security forces. " + filler)
    long_ = "A headline for the piece\n\n" + ("The council met on Tuesday and voted. " * 60).strip()
    sig = "A headline for the piece\n\n" + filler + " A significant shift followed. " + filler

    def run(*outs):
        outputs[:] = outs
        calls.clear()
        return gen("prompt", "system", spec=spec, label="t")

    r, n = run(slop, slop)
    check("still slop after the retry: the SENTENCE is cut and the piece ships (P1-18)",
          r is not None and n == 2 and "underscores" not in r["text"]
          and r["text"].count("The council met") == 24,
          f"result={r is not None} calls={n}")
    bare = "A headline for the piece\n\nThis incident underscores the vulnerability."
    r, n = run(bare, bare)
    check("a piece that is nothing but slop has nothing left, and is dropped", r is None)
    r, n = run(slop, clean)
    check("clean on regeneration ships", r is not None and "underscores" not in r["text"])
    check("the retry names the term", len(calls) == 2 and "underscores" in calls[1])
    r, n = run(long_, long_)
    check("a length finding alone still ships the better attempt", r is not None and n == 2)
    r, n = run(sig)
    check("a significance adjective is deleted, not dropped, and ships on one call",
          r is not None and "significant" not in r["text"].lower() and n == 1,
          f"result={r is not None} calls={n}")


# ---------------------------------------------------------------------------
# W-T15  verify_sections carries the kill list verbatim (W-10)
# ---------------------------------------------------------------------------
def test_kill_list_parity():
    """verify_sections runs against the live site with no repo on the path,
    so W-10 carries its own copy of the two patterns. Copies drift; this is
    the same guard `test_constant_parity` puts on MAX_HEADLINE_CHARS."""
    print("\nW-T15  verify_sections W-10 kill list")
    import importlib.util
    from utils import prohibited_terms as pt
    spec = importlib.util.spec_from_file_location("verify_sections", VERIFY_PY)
    vs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vs)
    check("SLOP_PATTERN agrees", vs.SLOP_PATTERN == pt.SLOP_PATTERN)
    check("SIGNIFICANCE_WORDS agree", vs.SIGNIFICANCE_WORDS == pt.SIGNIFICANCE_WORDS)

    page = ("<html><head><title>Issue \u2014 significant</title></head><body>"
            "<script>var x = 'robust';</script>"
            "<p>Denmark has established robust mechanisms for consultation.</p>"
            "<blockquote>a robust reply, the minister said</blockquote>"
            "<p>Officials reported no significant damage.</p>"
            "<q>it underscores nothing</q></body></html>")
    hits = vs.kill_list_hits(page)
    check("W-10 catches the hit in Void's prose", len(hits) == 1 and "'robust'" in hits[0], str(hits))
    check("W-10 ignores head, script, blockquote, q and a negation", len(hits) == 1, str(hits))
    check("W-10 passes clean prose",
          vs.kill_list_hits("<p>Two of the five largest banks passed the increase to savers.</p>") == [])
    check("W-10 catches scaffolding",
          any("this isn" in h for h in vs.kill_list_hits("<p>This isn&#x27;t just about bases.</p>")))


# ---------------------------------------------------------------------------
# W-T10  The Week in Brief contains a week
# ---------------------------------------------------------------------------
def test_week_spread():
    """The section whose entire premise is THE WEEK was one day of it.

    `_generate_week_recap` took `clusters[:10]` off a query sorted by
    `headline_rank DESC`, and all ten published items matched daily-feed
    headlines from a single date: Saturday's front page, re-summarised.
    """
    print("\nW-T10  week in brief spans the week")
    # The generator cannot be imported without a DB, so the pure helper is
    # re-read as source and exec'd alone. This is the seam weekly_parse exists
    # to remove; `_spread_over_week` is next in line to move there.
    src = (ROOT / "pipeline" / "briefing" / "weekly_digest_generator.py").read_text()
    body = src[src.index("def _spread_over_week"):src.index("def _generate_week_recap")]
    ns = {}
    exec(compile(body, "weekly_digest_generator.py", "exec"), ns)
    spread = ns["_spread_over_week"]

    # Six days, five stories a day, ranked: the old slice returns Monday five
    # times over.
    week = [{"id": f"{d}-{r}", "first_published": f"2026-09-{14 + d}T08:00:00Z"}
            for d in range(6) for r in range(5)]
    picked = spread(week, 10)
    days = {c["first_published"][:10] for c in picked}
    check("ten items cover six days", len(days) == 6, f"{len(days)} day(s)")
    check("strongest of each day comes first",
          picked[0]["id"].endswith("-0") and picked[1]["id"].endswith("-0"))
    check("takes exactly what it was asked for", len(picked) == 10, str(len(picked)))

    one_day = [{"id": str(i), "first_published": "2026-09-14T08:00:00Z"} for i in range(20)]
    check("a one-day week degrades to rank order",
          [c["id"] for c in spread(one_day, 3)] == ["0", "1", "2"])
    check("undated rows do not crash", len(spread([{"id": "a"}, {"id": "b"}], 5)) == 2)


def test_most_polarized():
    """"Where the sources disagreed most" printed junk under a false label.

    It sorted the raw cluster pool by divergence. Issue 38 printed a Chilean
    lottery result, a price list with ONE source (a one-source story has no
    sources to disagree) and an RSS headline calling a named anchor's
    coverage "Smears" with no attribution (editorial audit F8, 2026-12-16).
    The list is now drawn only from the week's printed stories with at least
    five outlets, and the page renders only items that carry that count.
    """
    print("\nW-T10b  most polarized: printed stories with five or more sources")
    src = (ROOT / "pipeline" / "briefing" / "weekly_digest_generator.py").read_text()
    ns = {}
    for start, end in (("def _one_per_thread", "# The Week in Bias prints `total_scored`"),
                       ("#: \"Where the sources disagreed most\"", "# ── SECTION 6")):
        if start not in src:
            check(f"generator carries {start!r}", False)
            return
        i = src.index(start)
        body = src[i:src.index(end, i)]
        exec(compile(body, "weekly_digest_generator.py", "exec"), ns)
    report = ns["_generate_bias_report"]
    floor = ns.get("POLARIZED_MIN_SOURCES")
    check("the floor is five outlets", floor == 5, str(floor))

    raw = [  # the cluster pool: never printed, highest divergence of the week
        {"id": "lottery", "title": "Sorteo Especial 319: resultados", "divergence_score": 99,
         "source_count": 2},
        {"id": "smear", "title": "Anchor Smears and Blames Party", "divergence_score": 95,
         "source_count": 1},
    ]
    printed = [
        {"id": "p1", "title": "Ceasefire talks stall", "divergence_score": 60,
         "source_count": 12, "story_thread_id": "t1", "printed_on": "2026-12-08"},
        {"id": "p1b", "title": "Ceasefire talks stall again", "divergence_score": 61,
         "source_count": 14, "story_thread_id": "t1", "printed_on": "2026-12-09"},
        {"id": "p2", "title": "Price list", "divergence_score": 90,
         "source_count": 1, "story_thread_id": "t2", "printed_on": "2026-12-10"},
        {"id": "p3", "title": "Budget vote", "divergence_score": 70,
         "source_count": 5, "story_thread_id": "t3", "printed_on": "2026-12-11"},
        {"id": "p4", "title": "Port strike", "divergence_score": 80,
         "source_count": 4, "story_thread_id": "t4", "printed_on": "2026-12-12"},
    ]
    stats = {"total_scored": 100, "avg_lean": 50.0, "lean_std": 12.0,
             "avg_rigor": 50.0, "avg_sensationalism": 10.0}
    text, data = report(raw + printed, stats, "world", printed=printed)
    mp = data.get("most_polarized") or []
    titles = [m.get("title") for m in mp]
    check("only printed stories, never the raw cluster pool",
          not {"Sorteo Especial 319: resultados", "Anchor Smears and Blames Party"} & set(titles),
          str(titles))
    check("only stories with five or more sources",
          titles == ["Budget vote", "Ceasefire talks stall again"], str(titles))
    check("every item carries its source_count",
          all(isinstance(m.get("source_count"), int) and m["source_count"] >= 5 for m in mp),
          json.dumps(mp))
    check("the text names only the same stories", "Sorteo" not in text and "Price list" not in text)
    _, none = report(raw, stats, "world", printed=None)
    check("no printed rows, no list", (none.get("most_polarized") or []) == [],
          json.dumps(none.get("most_polarized")))

    tsx = (ROOT / "frontend" / "app" / "weekly" / "components" / "BiasReport.tsx").read_text()
    m = re.search(r"POLARIZED_MIN_SOURCES\s*=\s*(\d+)", tsx)
    check("BiasReport.tsx carries the same floor", bool(m) and int(m.group(1)) == floor,
          m.group(0) if m else "missing")
    check("BiasReport.tsx renders only items carrying source_count at the floor",
          bool(re.search(r'typeof p\.source_count === "number" && p\.source_count >= POLARIZED_MIN_SOURCES',
                         tsx)))
    # Mirror the page's filter on the committed issues: whatever it would
    # render has the count, so an issue written before the fix renders none.
    try:
        issues = json.loads(ISSUES_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        issues = []
    shown = [(i.get("issue_number"), p.get("title")) for i in issues
             for p in ((i.get("bias_report_data") or {}).get("most_polarized") or [])
             if isinstance(p.get("source_count"), int) and p["source_count"] >= 5]
    legacy = [i.get("issue_number") for i in issues
              if any("source_count" not in p
                     for p in ((i.get("bias_report_data") or {}).get("most_polarized") or []))]
    print(f"  committed issues: {len(shown)} item(s) would render; "
          f"{len(legacy)} issue(s) predate the field and render no list")


# ---------------------------------------------------------------------------
# W-T11  End matter: the colophon, the delta, the corrections, the week rail
# ---------------------------------------------------------------------------
def test_end_matter():
    """The four things an issue can print that cost nothing to produce.

    Every figure here was already stored on the row and rendered nowhere, or
    already fetched and thrown away. The assertions are about the CONTRACT
    between the generator and the page: a field the colophon prints must
    survive `build_weekly_row`, and a JSON column must leave it as a STRING.

    That last one is not hypothetical. `audio_chapters` shipped as a raw Python
    list for one commit, which the SQLite shim cannot bind: the first run that
    rendered an audio edition would have failed its upsert entirely. The
    fixture carries chapters now so the JSON-column loop in W-T05 exercises it.
    """
    print("\nW-T11  end matter")
    fx = json.loads((FIXTURES / "weekly_inputs.json").read_text())
    row = build_weekly_row(**{k: v for k, v in fx.items() if not k.startswith("_")})

    # The colophon prints these. A colophon that says "assembled from null
    # articles" is worse than no colophon, so the row has to carry them.
    for field in ("total_articles", "total_clusters", "gemini_calls_used",
                  "generation_duration_seconds"):
        check(f"the colophon can read {field}", row.get(field) is not None,
              repr(row.get(field)))

    days = json.loads(row["week_days"])
    check("the week rail persisted", len(days) >= 3, f"{len(days)} day(s)")
    check("every day carries a date and a headline",
          all(d.get("date") and d.get("headline") for d in days))
    check("the days are in order",
          [d["date"] for d in days] == sorted(d["date"] for d in days))

    # Every JSON column is a string. The loop in W-T05 asserts they PARSE;
    # this asserts the type directly, because a list that happens to be empty
    # parses as nothing and slips through.
    from briefing.weekly_parse import build_weekly_row as _b  # noqa: F401
    for k in sorted(_weekly_pjson_fields()):
        if k in row and row[k] is not None:
            check(f"row[{k}] is a string, not a Python object",
                  isinstance(row[k], str), type(row[k]).__name__)


def test_end_matter_frontend():
    """The components exist, are wired, and nothing prints a figure it lacks."""
    print("\nW-T11b end matter, on the page")
    issue = (WEEKLY_TSX / "WeeklyIssue.tsx").read_text()
    for name in ("Colophon", "WeekDelta", "Corrections", "WeekRail"):
        check(f"{name} is rendered by the issue", f"<{name}" in issue)

    # The delta must never say "last week". The archive has gaps: the two
    # published issues are three weeks apart, and a comparison labelled from a
    # week it did not read is exactly the unearned claim the section exists to
    # catch.
    # Comments stripped: the file DISCUSSES the phrase it must not render, and
    # a gate that fails on its own explanation teaches people to delete the
    # explanation.
    delta = _strip_comments((WEEKLY_TSX / "components" / "WeekDelta.tsx").read_text())
    check("the delta names the week it compared against",
          "formatArchiveRange" in delta, "")
    check("the delta never claims to compare against last week",
          "last week" not in delta.lower())

    # A correction is an editorial act, so the box must not read from the live
    # feedback store even if one became reachable at build.
    corr = (WEEKLY_TSX / "components" / "Corrections.tsx").read_text()
    check("corrections render even when empty", "Nothing corrected" in corr)
    check("corrections point a reader at /feedback", "/feedback/" in corr)

    # The composed share card, which replaced the hotlinked cover photograph.
    meta = (WEEKLY_TSX / "issueMeta.ts").read_text()
    check("issueMeta yields to the opengraph-image file",
          "delete og.images" in meta)
    check("the card exists", (WEEKLY_TSX / "ogCard.tsx").exists())
    for route in ("opengraph-image.tsx", "[week]/opengraph-image.tsx"):
        path = WEEKLY_TSX / route
        check(f"{route} is force-static", path.exists()
              and 'dynamic = "force-static"' in path.read_text())


# ---------------------------------------------------------------------------
# W-T08  Document structure: one h1, no skipped level, no dead contents anchor
# ---------------------------------------------------------------------------
def _strip_comments(src):
    """Drop /* ... */ blocks. These files DISCUSS their heading levels, and a
    comment reading "the issue's own <h1>" is not a rendered heading."""
    return re.sub(r"/\*.*?\*/", "", src, flags=re.S)


def _headings():
    """Every heading the weekly tree renders, as (file, level)."""
    out = []
    for f in sorted(WEEKLY_TSX.rglob("*.tsx")):
        for m in re.finditer(r"<h([1-6])[\s>]", _strip_comments(f.read_text())):
            out.append((f.name, int(m.group(1))))
    return out


def test_document_structure():
    """The audit found four structural defects here at once, none of them visible.

    `CoverOpening` hard-coded <h1> and is rendered once per cover feature, so
    the document had two; the cover headline, the largest text on the page, was
    a <p>; the polarized label was an <h4> directly under an <h2> plate; and
    Back Issues took a folio without ever being pushed into the contents, so
    the contents claimed the issue ended a section early.

    Source-level deliberately: it runs with no build, no browser and no
    network, which is what lets it sit in front of a merge. The built page is
    checked separately by the headless suite.
    """
    print("\nW-T08  document structure")
    hs = _headings()
    h1s = [f for f, lv in hs if lv == 1]
    check("exactly one h1 in the weekly tree", len(h1s) == 1, ", ".join(h1s))

    # Plates are h2 and each piece's own headline is h3. Anything deeper skips
    # a level, since nothing in the tree renders an h3-level container.
    deep = sorted({f"{f}:h{lv}" for f, lv in hs if lv > 3})
    check("no heading below h3", not deep, ", ".join(deep))

    # Every literal in-page anchor the contents offers must exist as an id.
    src = (WEEKLY_TSX / "WeeklyIssue.tsx").read_text()
    hrefs = set(re.findall(r'href:\s*"#(wk-[A-Za-z0-9_-]+)"', src))
    ids = set()
    for f in sorted(WEEKLY_TSX.rglob("*.tsx")):
        ids.update(re.findall(r'id=[{"`\s]*"?(wk-[A-Za-z0-9_-]+)', f.read_text()))
    dead = sorted(hrefs - ids)
    check("every contents anchor names a real section", not dead, ", ".join(dead))
    check("contents offers the back issues", "wk-archive" in hrefs)


# ---------------------------------------------------------------------------
# W-T07  The back-issue archive
# ---------------------------------------------------------------------------
ISSUES_JSON = ROOT / "frontend" / "build-data" / "weekly-issues.json"
ARCHIVE_JSON = ROOT / "frontend" / "public" / "data" / "weekly-archive.json"
AUDIO_DIR = ROOT / "frontend" / "public" / "audio"


def test_archive():
    """The archive is the ONLY durable record a past issue has.

    The weekly job restores the Actions cache and never saves it back (the
    daily pipeline is usually still running at 12:00 UTC and a save would lose
    a day), so the row it writes dies with the container. If an append-merge
    bug drops an issue here, that issue is gone.
    """
    print("\nW-T07  back-issue archive")
    if not ISSUES_JSON.exists():
        check("weekly-issues.json exists", False, str(ISSUES_JSON))
        return
    issues = json.loads(ISSUES_JSON.read_text())
    check("archive is a non-empty list", isinstance(issues, list) and bool(issues),
          f"{len(issues) if isinstance(issues, list) else '?'} issue(s)")

    from datetime import date
    keys = [(i.get("edition"), i.get("week_start")) for i in issues]
    check("every (edition, week) is unique", len(keys) == len(set(keys)))
    bad_days = [k[1] for k in keys
                if not k[1] or date.fromisoformat(str(k[1])[:10]).weekday() != 0]
    check("every week_start is a Monday", not bad_days, str(bad_days))

    mismatched = [i["week_start"] for i in issues
                  if i.get("issue_number") != weekly_window(
                      __import__("datetime").datetime.fromisoformat(
                          i["week_start"] + "T12:00:00+00:00")
                      + __import__("datetime").timedelta(days=7))[2]]
    check("every issue_number matches its week", not mismatched, str(mismatched))

    over = [(i["week_start"], len(c.get("headline") or ""))
            for i in issues for c in (i.get("cover_text") or [])
            if isinstance(c, dict) and len(c.get("headline") or "") > MAX_HEADLINE_CHARS]
    check("no archived cover headline is a paragraph", not over, str(over))

    # The newest archived issue and the published snapshot are the same issue.
    if WEEKLY_JSON.exists():
        live = json.loads(WEEKLY_JSON.read_text())
        newest = issues[0] if issues else {}
        check("newest archive entry matches weekly.json",
              newest.get("week_start") == live.get("week_start"),
              f"archive {newest.get('week_start')} vs live {live.get('week_start')}")

    # Every claimed enclosure has a committed file. Dead audio in the playlist
    # is worse than no audio: Supabase-hosted URLs from before the
    # decommission are cleared rather than carried.
    if ARCHIVE_JSON.exists():
        index = json.loads(ARCHIVE_JSON.read_text())
        check("archive index matches the issue list", len(index) == len(issues),
              f"{len(index)} vs {len(issues)}")
        missing = []
        for row in index:
            url = str(row.get("audio_url") or "")
            if not url.startswith("/audio/"):
                if url:
                    missing.append(f"{row.get('week_start')}: not a local path")
                continue
            path = AUDIO_DIR / url.split("?")[0][len("/audio/"):]
            if not path.exists():
                missing.append(f"{row.get('week_start')}: {path.name} not committed")
        check("every archived audio_url has a committed file", not missing,
              "; ".join(missing))


# ---------------------------------------------------------------------------
# W-T12  No published count may be a query cap
# ---------------------------------------------------------------------------
# Two issues shipped "500 story clusters" and one shipped "3,000 articles
# scored". Neither was a measurement: each was the ceiling of a bare .limit(),
# printed on the page as an exact number. A count that lands exactly on a round
# ceiling is a claim nobody made, so it has to be flagged or it has to go.
#
# These are the ceilings the weekly's queries have ever used. A published count
# sitting on one is guilty until the row says it was truncated.
QUERY_CAPS = {500, 1000, 3000, 5000, 20000, 60000}


def _cap_findings(row):
    """(field, value) for every count on this row that is a bare query cap."""
    brd = row.get("bias_report_data") or {}
    if isinstance(brd, str):
        brd = json.loads(brd)
    stats = brd.get("stats") or {}

    found = []
    if row.get("total_clusters") in QUERY_CAPS and not brd.get("clusters_truncated"):
        found.append(("total_clusters", row["total_clusters"]))
    if stats.get("total_scored") in QUERY_CAPS and not stats.get("truncated"):
        found.append(("bias_report_data.stats.total_scored", stats["total_scored"]))
    return found


def test_no_cap_published_as_count():
    print("\nW-T12  no published count is a query cap")
    seen = 0
    for path in (WEEKLY_JSON, ISSUES_JSON):
        if not path.exists():
            check(f"{path.name} exists", False, str(path))
            continue
        blob = json.loads(path.read_text())
        rows = blob if isinstance(blob, list) else [blob]
        for row in rows:
            if not isinstance(row, dict):
                continue
            seen += 1
            bad = _cap_findings(row)
            check(f"{path.name} #{row.get('issue_number')} publishes counts, not caps",
                  not bad,
                  "; ".join(f"{f} == {v}, unflagged" for f, v in bad))
    check("there was something to check", seen > 0, f"{seen} issue row(s)")

    # The flag itself has to reach the two components that print the number.
    colophon = (ROOT / "frontend" / "app" / "weekly" / "components" / "Colophon.tsx").read_text()
    bias = (ROOT / "frontend" / "app" / "weekly" / "components" / "BiasReport.tsx").read_text()
    check("the colophon reads clusters_truncated",
          "clusters_truncated" in colophon)
    check("the colophon hedges both of its figures",
          colophon.count("{atLeast}") >= 2, f"{colophon.count('{atLeast}')} hedge(s)")
    check("The Week in Bias reads clusters_truncated",
          "clusters_truncated" in bias)


# The ten columns export_static.py:280 projects onto. Kept here verbatim so a
# change to either side shows up as a test failure rather than as a silent
# divergence between the index and the issues it indexes.
INDEX_COLS = ("id", "issue_number", "edition", "week_start", "week_end",
              "cover_headline", "cover_image_url", "audio_url",
              "audio_duration_seconds", "created_at")


def test_archive_is_derived():
    """weekly-archive.json is a projection of weekly-issues.json, not a peer.

    On 2026-09-20 the two disagreed about what issue #26 WAS. The cover page
    served "Greenland's Arctic Calculus", generated 17:52, while the back-issue
    index served "Trump Mocks Banned Reporters", generated 20:44. Same number,
    two different issues, both live.

    The scheduled run regenerated #26 and committed all three files. A branch
    whose checkout predated that then ran a backfill against the older copy and
    touched only weekly.json and weekly-issues.json, and the auto-merge put
    those two back while the archive kept the newer row. The workflow's own
    conflict guard is scoped to one run's push and never saw it.

    The archive is DERIVED, so the invariant is not "these three happen to
    agree" but "the index is the projection of the issues". Asserting the
    derivation catches any future writer that updates one file and not its
    siblings, which is the actual failure mode, rather than this one instance.
    """
    print("\nW-T13  the archive index is derived from the issues, not written beside them")
    if not (ISSUES_JSON.exists() and ARCHIVE_JSON.exists()):
        check("both files exist", False,
              f"issues={ISSUES_JSON.exists()} archive={ARCHIVE_JSON.exists()}")
        return

    issues = json.loads(ISSUES_JSON.read_text())
    archive = json.loads(ARCHIVE_JSON.read_text())
    issues = issues if isinstance(issues, list) else [issues]
    archive = archive if isinstance(archive, list) else [archive]

    check("the index has a row per issue", len(archive) == len(issues),
          f"{len(archive)} index row(s) for {len(issues)} issue(s)")

    by_number = {i.get("issue_number"): i for i in issues}
    for row in archive:
        num = row.get("issue_number")
        issue = by_number.get(num)
        if issue is None:
            check(f"index row #{num} has an issue", False, "no such issue")
            continue
        drift = [c for c in INDEX_COLS if row.get(c) != issue.get(c)]
        check(f"index row #{num} is the projection of its issue",
              not drift,
              "; ".join(f"{c}: index {row.get(c)!r} vs issue {issue.get(c)!r}"
                        for c in drift[:3]))

    # And the cover page must be the newest issue the archive knows about.
    if WEEKLY_JSON.exists() and issues:
        blob = json.loads(WEEKLY_JSON.read_text())
        current = blob if isinstance(blob, dict) else blob[0]
        newest = max(issues, key=lambda i: str(i.get("week_start") or ""))
        check("the cover page is the newest issue",
              current.get("issue_number") == newest.get("issue_number")
              and current.get("created_at") == newest.get("created_at"),
              f"cover #{current.get('issue_number')} at "
              f"{str(current.get('created_at'))[:19]} vs newest "
              f"#{newest.get('issue_number')} at "
              f"{str(newest.get('created_at'))[:19]}")


def test_grounding_cut():
    """W-T20  a sentence naming what the week never printed is cut (Rule 1).

    Issue #27's first draft carried "the U.S. withdrawal from the Joint
    Comprehensive Plan of Action"; Issue #26 carried "the High North" and
    "Cold War-era" bases. None were in that week's record. The false-cut cases
    are the ones the first version of this check got wrong on the real issue:
    "X and Y" read as one name, a possessive, a sentence opener.
    """
    print("\nW-T20  ground_text cuts unsourced names and numbers, and only those")
    from briefing.weekly_parse import ground_text
    src = ("President Donald Trump rejected Iran's plan. The United States and Iran remain at odds. "
           "Uzma Khan and Noreen Niazi were detained. Xi Jinping arrived for his first state visit "
           "to Washington since 2015. 58 sources covered it.")
    text = ("United States President Donald Trump rejected the plan. Pressure grew after the "
            "U.S. withdrawal from the Joint Comprehensive Plan of Action. Outside Xi's motorcade, "
            "58 outlets covered it.\n\nRussia reactivated Cold War-era bases in the High North "
            "in 1951. Uzma and Noreen were detained; the United States and Iran did not move.")
    kept, cut = ground_text(text, src)
    cut_s = " | ".join(c[0] for c in cut)
    check("an unsourced treaty name is cut", "Joint Comprehensive" in cut_s)
    check("an unsourced region, era and year are cut", "High North" in cut_s)
    check("a paraphrase of a sourced title and name is kept", "United States President Donald Trump" in kept)
    check("a possessive and a sourced number are kept", "Outside Xi's motorcade, 58 outlets" in kept)
    check("'X and Y' is two names, not one", "Uzma and Noreen were detained" in kept, cut_s)
    check("exactly two sentences cut", len(cut) == 2, f"{len(cut)}: {cut_s}")


def test_source_check():
    """W-T21  the Weekly's source check cuts what the model names, and fails closed."""
    print("\nW-T21  source check: cuts by sentence number, fails closed, drops fragments")
    import re as _re
    from briefing.weekly_source_check import check_texts, check_piece

    def fake(prompt, **kw):
        bad = [{"n": int(m.group(1)), "starts": " ".join(m.group(2).split()[:5]),
                "claim": "not in sources"}
               for m in _re.finditer(r"\[(\d+)\] ([^\n]*)", prompt)
               if "seaborne oil" in m.group(2) or "avoided" in m.group(2)]
        return {"unsupported": bad}

    cover = ("Trump rejected the plan on Saturday. The strait carries a substantial portion of "
             "the world's seaborne oil.\n\nIran said it would wait.")
    txt, cuts = check_piece(cover, "src", fake, label="cover")
    check("an unsupported background sentence is cut", "seaborne" not in (txt or ""), txt)
    check("the supported sentences and paragraphs survive",
          txt == "Trump rejected the plan on Saturday.\n\nIran said it would wait.", repr(txt))
    outs, _ = check_texts(["One fact. Two facts.", "The talks avoided Taiwan."], "src", fake, label="recap")
    check("a recap item cut whole does not ship; its neighbour does",
          outs == ["One fact. Two facts.", None], repr(outs))
    txt, _ = check_piece(cover, "src", lambda p, **k: None, label="cover")
    check("a piece the check cannot read does not ship", txt is None)
    txt, _ = check_piece(cover, "src", lambda p, **k: {"unsupported": [{"n": 99}]}, label="cover")
    check("a verdict on a sentence that does not exist cuts nothing and the piece is unread",
          txt is None, repr(txt))


def test_source_check_alignment():
    """W-T21b  the source check reads each piece against its own evidence, cuts the
    sentence the model described, and calls a missing source a checker error.

    The Issue #27 run (weekly-digest run 37105730672, 2026-10-03) handed every
    call the whole week (134 printed stories, 407,306 characters) and marked
    10 of 10 recap briefs wholly unsupported though every fact was in the
    prompt; its claim "one shooting near Johannesburg, killing 17" cut the
    Cape Town sentence; and the splitter cut "U.S. President Donald Trump" in
    two, so "President Donald Trump during this brief visit." was checked,
    and cut, as a sentence of its own.
    """
    print("\nW-T21b source check: one splitter, verified alignment, per-piece evidence, checker errors")
    import re as _re
    from briefing.weekly_parse import split_sentences, ground_text
    from briefing.weekly_source_check import (
        check_texts, check_piece, number_sentences, select_evidence, source_text,
        SOURCE_BUDGET_CHARS)

    # 1. The splitter.
    item = ("Mayor Zohran Mamdani said he cannot arrest Netanyahu, and the Prime Minister is not "
            "scheduled to meet with U.S. President Donald Trump during this brief visit. "
            "Gen. Dan Caine said \"We will hold the line.\" He spoke at 9 a.m. on Sept. 24 "
            "outside No. 10 Downing St. after Donald J. Trump left. Oil fell 3.2%.")
    sents = split_sentences(item)
    check("a recap item with U.S., a title, a quotation, initials and a decimal splits in four",
          len(sents) == 4 and sents[0].endswith("brief visit.")
          and sents[1] == 'Gen. Dan Caine said "We will hold the line."'
          and sents[3] == "Oil fell 3.2%.", repr(sents))
    check("a dotted acronym still ends a sentence before a sentence opener",
          split_sentences("Talks were held in the U.S. The deal failed.")
          == ["Talks were held in the U.S.", "The deal failed."])
    check("the source check and ground_text segment the same way",
          number_sentences(item + "\n\nA second paragraph.") == [sents, ["A second paragraph."]])
    kept, cut = ground_text(item, "Zohran Mamdani. Netanyahu. Prime Minister. President Donald Trump. "
                                  "Oil fell 3.2%.")
    check("ground_text cuts the U.S. sentence whole, never its tail alone",
          not any(s.startswith("President Donald Trump during") for s, _ in cut)
          and "meet with U.S." not in kept, repr([s[:40] for s, _ in cut]))

    # 2. Alignment: the model's number is checked against the words it echoes.
    shootings = ("At least 27 people died in two mass shootings, one near Johannesburg killing 17. "
                 "The second, near Cape Town, killed 10. Police have made no arrests in either.")
    seen = {}

    def per_claim(prompt, **kw):  # numbers claims, not sentences, as the 10-03 run did
        seen["prompt"] = prompt
        return {"unsupported": [
            {"n": 1, "starts": "At least 27 people died in", "claim": "27 died"},
            {"n": 2, "starts": "At least 27 people died", "claim": "one near Johannesburg, 17"},
            {"n": 3, "starts": "The second, near Cape Town,", "claim": "Cape Town, 10"},
        ]}
    outs, cuts = check_texts([shootings], "SRC", per_claim, label="recap", max_cut_share=1.0)
    cut_s = [c[1] for c in cuts]
    check("a verdict numbered on the wrong sentence cuts the sentence its words open",
          "Police have made no arrests in either." not in cut_s
          and outs[0] == "Police have made no arrests in either.", repr(cut_s))

    def stray(prompt, **kw):
        return {"unsupported": [{"n": 2, "starts": "Iran seized a tanker on", "claim": "x"}]}
    outs, cuts = check_texts([shootings, "Iran said it would wait."], "SRC", stray, label="recap")
    check("a verdict whose words open no sentence is never cut by number; its text is unread",
          outs[0] is None and outs[1] == "Iran said it would wait." and not cuts, repr(outs))

    def no_echo(prompt, **kw):
        return {"unsupported": [{"n": 1, "claim": "x"}]}
    check("a verdict with no echo is not trusted", check_piece(shootings, "SRC", no_echo)[0] is None)

    # 3. A missing source is a checker error, never a finding.
    calls = []
    errs = []

    def counting(prompt, **kw):
        calls.append(prompt)
        return {"unsupported": []}
    txt, cuts = check_piece(shootings, "   ", counting, label="cover 1", errors=errs)
    check("a piece checked against empty sources does not ship, spends no call, logs a checker error",
          txt is None and not calls and not cuts and errs and "no sources" in errs[0][1], repr(errs))
    errs = []
    outs, cuts = check_texts(["Iran said it would wait.", shootings], "SRC", counting,
                             label="recap", missing=[False, True], errors=errs)
    check("a recap item whose own story is absent is a checker error; its neighbour ships",
          outs == ["Iran said it would wait.", None] and not cuts
          and [w for w, _ in errs] == ["recap 2"], repr((outs, errs)))
    check("the absent item is not shown to the model at all", "Johannesburg" not in calls[-1])

    # 4. Per-piece evidence, on the committed printed week of Issue #27.
    from utils.archive_store import archive_present, load_archive
    if not archive_present(BUILD_DATA):
        check("the printed archive is present for the evidence test", False)
        return
    archive = load_archive(BUILD_DATA)
    week = [dict(r, id=r.get("source_cluster_id") or r.get("id"))
            for r in _printed_rows(archive, "2026-09-21", "2026-09-27")
            if isinstance(r.get("summary"), str) and r["summary"].strip()]
    whole = len(source_text(week))
    picks = [r for r in week if any(k in r["title"] for k in (
        "Imran Khan", "Bars CNN", "United Russia", "South Africa Mass", "Air Refueling"))][:5]
    texts = [" ".join(split_sentences(r["summary"])[:3]) for r in picks]
    rows, missing = select_evidence(texts, week, [[r["id"]] for r in picks])
    size = len(source_text(rows))
    check("each recap item's own printed story is in its evidence",
          len(picks) == 5 and all(any(e is r for e in rows) for r in picks), str(len(picks)))
    check(f"the evidence is a fraction of the week ({size:,} of {whole:,} chars), under budget",
          size <= SOURCE_BUDGET_CHARS + 2 and size < whole / 4)
    check("no item is flagged missing when its story was printed", missing == [False] * 5)
    rows, missing = select_evidence(texts[:1], week, [["not-a-printed-story"]])
    check("an item whose own story is not in the printed week is flagged missing", missing == [True])

    # 5. A stub that does the job honestly: a sentence is unsupported when a
    #    number or capitalised name in it is absent from the SOURCES it got.
    def honest(prompt, **kw):
        src, text = prompt.split("\n\nTEXT:\n", 1)
        bad = []
        for m in _re.finditer(r"^\[(\d+)\] (.*)$", text, _re.M):
            terms = _re.findall(r"\d[\d,.]*\d|\d|[A-Z][a-z]{3,}", m.group(2))
            if any(t not in src for t in terms[1:]):
                bad.append({"n": int(m.group(1)), "starts": " ".join(m.group(2).split()[:5]),
                            "claim": "absent"})
        return {"unsupported": bad}
    rows, missing = select_evidence(texts, week, [[r["id"]] for r in picks])
    outs, cuts = check_texts(texts, source_text(rows), honest, label="recap", missing=missing)
    check("recap briefs restating their own printed stories all ship, uncut",
          outs == texts and not cuts, f"{len(cuts)} cut: {[c[1][:50] for c in cuts[:3]]}")


# ---------------------------------------------------------------------------
# W-T22  Every quotation is verbatim in that week's printed stories, and every
#        recap item is a story Void printed that week
# ---------------------------------------------------------------------------
# Issue #26 set Rasmussen's reported paraphrase ("binding agreement") as a
# direct quote, ran a Trump quote a clause past the printed one, quoted
# "EVER have a base", which no story carried, and credited Mette Frederiksen's
# line to Jens-Frederik Nielsen. Its Week in Brief carried five items no
# printed story of the week held. `ground_text` saw none of it: every name and
# number in those sentences was sourced. Quotation marks are a claim about
# somebody's exact words, so this is literal.
#
# The corpus is the archive's printed rows for week_start..week_end, and only
# the fields Stage 2 wrote: title, summary, consensus, divergence.
BUILD_DATA = ROOT / "frontend" / "build-data"

#: Void's own section titles may be quoted as names. Nothing else is allowed.
SECTION_TITLE_QUOTES = frozenset({
    "The Brief", "The Argument", "The Week in Bias", "The Week in Brief", "On Air",
    "Deep Dive", "The Cover", "Void News",
})

#: Issues checked against something other than the printed week, with why.
EXEMPT_ISSUES = {
    23: ("the pilot (week of 2026-08-24). The archive holds printed stories for "
         "2026-08-24 and 08-25 only; 08-26..30 were never written to "
         "printed_stories, so its quotations cannot be checked against the week "
         "they came from. It predates the printed record, not the rule."),
}

#: A recap headline maps to a printed title when this share of its content
#: words appear in one.
RECAP_TITLE_OVERLAP = 0.5
_STOP = frozenset("the a an of in on at to for and or as by with from after over amid its his her "
                  "their is are was were be new says say said".split())


def _printed_rows(archive, week_start, week_end):
    return [r for r in archive if week_start <= str(r.get("printed_on") or "") <= week_end]


def _printed_corpus(rows):
    out = []
    for r in rows:
        out.append(r.get("title") or "")
        out.append(r.get("summary") or "")
        for k in ("consensus_points", "divergence_points"):
            v = r.get(k) or []
            out.extend(v if isinstance(v, list) else [str(v)])
    return "\n".join(out)


def _content_words(s):
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9']+", (s or "").lower().replace("’", "'"))
            if len(w) > 2 and w not in _STOP}


def issue_quote_findings(issue, rows):
    """(where, quote) for every quotation in the issue not verbatim in `rows`."""
    from briefing.weekly_parse import unsourced_quotes
    corpus = _printed_corpus(rows)
    texts = []
    for i, c in enumerate(issue.get("cover_text") or []):
        if isinstance(c, dict):
            texts += [(f"cover {i + 1}", c.get("text")), (f"cover {i + 1} headline", c.get("headline"))]
    texts.append(("editorial", issue.get("opinion_text")))
    texts.append(("editorial headline", issue.get("opinion_headline")))
    for i, o in enumerate(issue.get("opinions") or []):
        texts += [(f"column {i + 1}", o.get("text")), (f"column {i + 1} headline", o.get("headline"))]
    for d in issue.get("departments") or []:
        texts.append((f"department {d.get('slug')}", d.get("text")))
    for i, r in enumerate(issue.get("recap_stories") or []):
        texts += [(f"recap {i + 1}", r.get("summary")), (f"recap {i + 1} headline", r.get("headline"))]
    out = []
    for where, text in texts:
        for q in unsourced_quotes(text or "", corpus, allow=SECTION_TITLE_QUOTES):
            out.append((where, q))
    return out


# 2026-12-18: the export turned 314 old rule-based archive rows into headline
# only (their "summary" was publisher prose printed as Void's; CEO decision of
# 2026-12-17). An issue published before that quoted those summaries, so its
# quotation is no longer in the printed text. It is still checkable against the
# story's grounding index when it spans four words or more; a shorter one cannot
# be confirmed either way, which by house convention is a note, never a pass
# dressed as verification and never an accusation. Only issues whose week ended
# before the blanking, and only quotes no unblanked row holds, take this path.
BLANKED_ON = "2026-12-18"


def _blanked_row_quotes(issue, rows, findings, build=None):
    """Split `findings` into (still failing, cannot confirm). A quote is
    verified (dropped from both) when a blanked row's grounding index holds it."""
    blanked = [r for r in rows if r.get("summary_kind") == "headline_only"
               and not (r.get("summary") or "").strip()]
    if not findings or not blanked or str(issue.get("week_end") or "") >= BLANKED_ON:
        return findings, []
    from editorial import grounding as G
    from briefing.weekly_parse import _q_norm, _Q_EDGE
    build = Path(build) if build else ROOT / "frontend" / "build-data"
    verifiers = []
    for r in blanked:
        rec_path = build / G.DIRNAME / f"{r.get('source_cluster_id')}.json"
        if rec_path.exists():
            verifiers.append(G.Verifier(json.loads(rec_path.read_text())))
    failing, unconfirmable = [], []
    for where, q in findings:
        core = _q_norm(q).strip(_Q_EDGE)
        words = len(core.split())
        if words >= G.SHINGLE_WORDS and any(v.has_span(core) for v in verifiers):
            continue
        if words < G.SHINGLE_WORDS:
            unconfirmable.append((where, q))
        else:
            failing.append((where, q))
    return failing, unconfirmable


def issue_recap_findings(issue, rows):
    """Recap headlines that map to no printed story of the week, by id or title."""
    ids = {r.get("source_cluster_id") for r in rows} | {r.get("id") for r in rows}
    titles = [_content_words(r.get("title")) for r in rows]
    out = []
    for item in issue.get("recap_stories") or []:
        if item.get("cluster_id") and item["cluster_id"] in ids:
            continue
        words = _content_words(item.get("headline"))
        best = max((len(words & t) / len(words) for t in titles), default=0) if words else 0
        if best < RECAP_TITLE_OVERLAP:
            out.append(item.get("headline"))
    return out


def test_quotations_verbatim():
    print("\nW-T22  every quotation is verbatim in the week's printed stories; every brief is a printed story")
    from briefing.weekly_parse import ground_quotes, unsourced_quotes

    # Planted defects, from Issue #26 itself.
    printed = [{
        "printed_on": "2026-09-19", "source_cluster_id": "c-greenland",
        "title": "Denmark, Greenland Affirm Sovereignty After US Deal on Arctic Security",
        "summary": ('Danish Foreign Minister Lars Lokke Rasmussen said a time of uncertainty will '
                    'hopefully give way to a binding agreement. Trump, on Truth Social, said the '
                    'United States will "FOREVER have the complete ability to do what is necessary '
                    'in Greenland" to secure its security and that of the United States.'),
        "consensus_points": ['Trump states the deal gives the United States "permanent control".'],
        "divergence_points": [],
    }]
    corpus = _printed_corpus(printed)
    exact = 'Trump said the US would "FOREVER have the complete ability to do what is necessary in Greenland."'
    extended = ('Trump said the US would "FOREVER have the complete ability to do what is necessary in '
                'Greenland in order to secure and defend the security of Greenland."')
    paraphrase = 'Rasmussen said uncertainty would "hopefully give way to a binding agreement that strengthens security."'
    invented = 'Trump added that "no U.S. adversary can EVER have a base in Greenland."'
    curly = "Trump spoke of “permanent control” over the island."
    titled = 'Void scored them in "The Week in Bias".'
    check("an exact quotation passes", unsourced_quotes(exact, corpus) == [])
    check("an EXTENDED quotation fails (planted: Issue #26's Trump quote)",
          len(unsourced_quotes(extended, corpus)) == 1)
    check("a PARAPHRASE set as a quotation fails (planted: Rasmussen's binding agreement)",
          len(unsourced_quotes(paraphrase, corpus)) == 1)
    check("an invented quotation fails (planted: EVER have a base)",
          len(unsourced_quotes(invented, corpus)) == 1)
    check("curly quotation marks are read too", unsourced_quotes(curly, corpus) == [])
    check("a curly quotation that is not in the source fails",
          len(unsourced_quotes("He called it “a binding pact”.", corpus)) == 1)
    check("a section title may be quoted as a name, and only via the allowlist",
          unsourced_quotes(titled, corpus, allow=SECTION_TITLE_QUOTES) == []
          and len(unsourced_quotes(titled, corpus)) == 1)
    kept, cut = ground_quotes("Denmark replied. " + paraphrase + " Trump answered.", corpus)
    check("the generator's cut removes the misquoting sentence and keeps its neighbours",
          kept == "Denmark replied. Trump answered." and len(cut) == 1, repr(kept))

    issue = {"recap_stories": [
        {"headline": "Denmark and Greenland Affirm Sovereignty", "cluster_id": "x"},
        {"headline": "Anything at all", "cluster_id": "c-greenland"},
        {"headline": "Jehovah's Witnesses Update Blood Transfusion Stance", "cluster_id": "y"},
    ]}
    check("a brief maps by printed id or by its title; one with neither fails (planted: Jehovah's Witnesses)",
          issue_recap_findings(issue, printed) == ["Jehovah's Witnesses Update Blood Transfusion Stance"],
          str(issue_recap_findings(issue, printed)))

    # The committed issues.
    from utils.archive_store import archive_present, load_archive
    if not archive_present(BUILD_DATA):
        check("the printed archive exists", False, str(BUILD_DATA))
        return
    archive = load_archive(BUILD_DATA)
    seen = 0
    for path in (ISSUES_JSON, WEEKLY_JSON):
        blob = json.loads(path.read_text())
        for issue in (blob if isinstance(blob, list) else [blob]):
            n = issue.get("issue_number")
            if n in EXEMPT_ISSUES:
                print(f"  [skip] #{n}: {EXEMPT_ISSUES[n][:90]}...")
                continue
            rows = _printed_rows(archive, issue.get("week_start") or "", issue.get("week_end") or "")
            days = {r.get("printed_on") for r in rows}
            check(f"{path.name} #{n}: the archive holds the printed week", len(days) >= 5,
                  f"{len(days)} printed day(s)")
            q = issue_quote_findings(issue, rows)
            q, unconfirmable = _blanked_row_quotes(issue, rows, q)
            for w, s in unconfirmable:
                print(f"  [note] #{n} {w}: {s[:60]!r} cannot be confirmed: its story's "
                      "summary was removed from the archive on 2026-12-18 and the quote is "
                      "under the index's four words")
            check(f"{path.name} #{n}: every quotation is verbatim in the printed week", not q,
                  "; ".join(f"{w}: {s[:60]!r}" for w, s in q[:6]))
            rc = issue_recap_findings(issue, rows)
            check(f"{path.name} #{n}: every brief is a story printed that week", not rc, str(rc))
            seen += 1
    check("there was a committed issue to check", seen > 0)


def test_cover_picture_is_the_leads():
    """W-T19  every picture names the story it sits on.

    Issue #30 printed the White House Correspondents' Dinner shooting over a
    Black Sea story and Issue #28 an oil-price chart over a cockpit attack:
    each picture was a dropped lead's. Issue #32 (2026-11-04) printed a deer
    tick ("Lyme disease") over the Ebola cover: it shared the one word
    "disease". So a caption must share a content word with its story (head,
    reported title, timeline), and when it shares only ONE, that word must be
    a name: an acronym, or a word capitalised mid-sentence in the story's
    reported titles or its own text. Run over every committed issue, the
    cover and every cover item's picture.
    """
    print("\nW-T19  every picture belongs to its story")
    from media.image_search import _subject_words, name_words
    path = ROOT / "frontend/build-data/weekly-issues.json"
    issues = json.loads(path.read_text()) if path.exists() else []
    for issue in issues:
        covers = issue.get("cover_text")
        if isinstance(covers, str):
            covers = json.loads(covers or "[]")
        covers = [c for c in (covers or []) if isinstance(c, dict)]
        lead = covers[0] if covers else {}
        slots = []
        if issue.get("cover_image_url"):
            slots.append(("cover", issue.get("cover_image_caption"),
                          {**lead, "headline": issue.get("cover_headline") or lead.get("headline")}))
        for n, c in enumerate(covers, 1):
            if c.get("image_url"):
                slots.append((f"item {n}", c.get("image_caption"), c))
        for where, cap, story in slots:
            cap = (cap or "").strip()
            texts = [story.get("headline") or "", story.get("cluster_title") or ""] + \
                [d.get("title") or "" for d in story.get("timeline") or []]
            words = set().union(*[_subject_words(t) for t in texts])
            shared = _subject_words(cap) & words
            names = name_words(*texts, (story.get("text") or "")[:800])
            ok = bool(cap) and (len(shared) >= 2 or bool(shared & names))
            check(f"Issue #{issue.get('issue_number')} {where}: picture {cap[:40]!r} "
                  f"is of {str(story.get('headline'))[:40]!r}", ok,
                  "" if ok else ("no caption" if not cap else
                                 f"shares only {sorted(shared) or 'nothing'}, not a name"))

def test_blanked_row_quotes():
    """The 2026-12-18 fallback relieves only what it must: planted cases."""
    import tempfile
    blank = {"summary_kind": "headline_only", "summary": "", "source_cluster_id": "x"}
    long_q = ("column 1", "the trains collided at full speed near the station")
    short_q = ("column 2", "all necessary measures")
    with tempfile.TemporaryDirectory() as d:   # no grounding record: nothing verifies
        old = {"week_end": "2026-11-01"}
        failing, unconf = _blanked_row_quotes(old, [blank], [long_q, short_q], build=d)
        check("blanked week: a long quote the index cannot vouch for still fails",
              failing == [long_q], str(failing))
        check("blanked week: a quote under four words is 'cannot confirm', not a pass",
              unconf == [short_q], str(unconf))
        new = {"week_end": "2026-12-20"}
        failing, unconf = _blanked_row_quotes(new, [blank], [long_q, short_q], build=d)
        check("an issue written after the blanking gets no relief",
              failing == [long_q, short_q] and not unconf, str((failing, unconf)))
        failing, unconf = _blanked_row_quotes(old, [{"summary": "kept text"}], [short_q], build=d)
        check("a week with no blanked row gets no relief", failing == [short_q] and not unconf)


def main():
    print("void --weekly gates")
    test_headline_guard()
    test_weekly_window()
    test_export_reader_parity()
    test_committed_snapshot()
    test_build_weekly_row()
    test_class_parity()
    test_enforcement()
    test_drop_path()
    test_kill_list_parity()
    test_image_captions()
    test_cover_picture_is_the_leads()
    test_week_spread()
    test_most_polarized()
    test_end_matter()
    test_end_matter_frontend()
    test_document_structure()
    test_archive()
    test_no_cap_published_as_count()
    test_archive_is_derived()
    test_grounding_cut()
    test_source_check()
    test_source_check_alignment()
    test_quotations_verbatim()
    test_blanked_row_quotes()
    print()
    if _failures:
        print(f"FAILED ({len(_failures)}): " + ", ".join(_failures))
        return 1
    print("All weekly gates passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
