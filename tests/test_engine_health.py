#!/usr/bin/env python3
"""The engine's input is measured, and a collapse in it cannot pass silently.

For weeks half the roster was scored on a headline and nothing counted it
(`docs/proposals/OUTLET-BASELINE-PROGRAMME-2026-09-22.md` section 0). And on
2026-09-19..23 about 2,500 direct-feed articles a day fell back to their RSS
summary, the direct full-body share sat at 45-48% against 69-71% on healthy
runs, and nothing noticed that either. `validation/engine_health.py` measures
both; `export_static.py` writes them to `frontend/build-data/engine.json`.

Two modes:

  python tests/test_engine_health.py            (auto-merge CI)
      The measurement is right on a planted fixture, the gate fires on a planted
      collapse, and the committed engine.json is well formed and consistent.
      Deliberately does NOT fail on the data's floor here: a bad scraping day
      must not freeze every code branch (CLAUDE.md, "main is production").

  python tests/test_engine_health.py --floors   (pipeline.yml, AFTER the data commit)
      Fails the run when the committed engine.json is under the floor. The paper
      still ships; the run goes red, which is the alarm.

Runs with no network and no VOID_SQLITE_PATH.
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

from validation import engine_health as eh  # noqa: E402

ENGINE_JSON = ROOT / "frontend" / "build-data" / "engine.json"
failures: list[str] = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(name)


if "--floors" in sys.argv:
    health = json.loads(ENGINE_JSON.read_text(encoding="utf-8"))
    print(eh.format_summary(health))
    probs = eh.problems(health)
    # A floor that reads a stale file cannot fail. On the first run after rev 82
    # the export never rewrote engine.json (the workflow's VOID_EXPORT_ONLY list
    # omitted `engine`) and this check passed on the previous day's numbers.
    import os
    db = os.environ.get("VOID_SQLITE_PATH")
    if db and pathlib.Path(db).exists():
        newest = sqlite3.connect(db).execute(
            "select max(fetched_at) from articles").fetchone()[0]
        probs += eh.stale(health, newest)
    else:
        probs.append("VOID_SQLITE_PATH not set: cannot tell whether engine.json "
                     "describes this run")
    for w in eh.budget_warnings(health):
        print(f"  WARN  {w}")
    for p in probs:
        print(f"  FAIL  {p}")
    sys.exit(1 if probs else 0)


# --- 1. The measurement, on a planted fixture --------------------------------
def fixture(direct_full: int, direct_short: int) -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.executescript("""
        create table sources (id text primary key, rss_url text, political_lean_baseline text);
        create table articles (id text primary key, source_id text, word_count integer,
                               fetched_at text);
        create table bias_scores (article_id text, rationale text);
    """)
    c.execute("insert into sources values ('d1', 'https://outlet.example/rss', 'left')")
    c.execute("insert into sources values ('d2', 'https://other.example/feed', 'unrated')")
    c.execute("insert into sources values ('g1', "
              "'https://news.google.com/rss/search?q=site:x.example', 'right')")
    n = 0

    def art(sid, words, rationale=None, when="2026-09-25 16:00:00"):
        nonlocal n
        n += 1
        c.execute("insert into articles values (?,?,?,?)", (f"a{n}", sid, words, when))
        if rationale is not None:
            c.execute("insert into bias_scores values (?,?)", (f"a{n}", json.dumps(rationale)))

    for i in range(direct_full):
        art("d1", 400, {"lean": {"text_shift": [0.0, 2.0, -4.0][i % 3], "unscored": False}})
    for _ in range(direct_short):
        art("d1", 40, {"framing": {}})
    art("d2", 500, {"lean": {"text_shift": 9.0, "unscored": False}})    # unplaced: excluded
    art("d1", 500, {"lean": {"text_shift": 50.0, "unscored": True}})    # unscored: excluded
    for _ in range(4):
        art("g1", 11, {"framing": {}})                                   # headline only
    art("d1", 900, {"lean": {"text_shift": 7.0}}, when="2026-09-23 16:00:00")  # older run
    return c


h = eh.compute(fixture(direct_full=6, direct_short=2))
check("an article from an older run is outside the window", h["run"]["articles"] == 14,
      str(h["run"]))
check("a Google News feed is classed as google_news",
      h["feeds"]["google_news"]["articles"] == 4 and h["feeds"]["google_news"]["full_share"] == 0)
check("direct full share counts 150+ words over all direct articles",
      h["feeds"]["direct"]["full_share"] == round(8 / 10, 4), str(h["feeds"]["direct"]))
check("everything under 150 words is scored on the outlet alone",
      h["scoring"]["outlet_only"] == 6 and h["scoring"]["text_read"] == 8, str(h["scoring"]))
check("run.sources counts distinct outlets with an article in the window (d1, d2, g1)",
      h["run"].get("sources") == 3, str(h["run"]))
check("run.sources equals the two feed classes' sources (a source has one feed)",
      h["run"]["sources"] == h["feeds"]["direct"]["sources"] + h["feeds"]["google_news"]["sources"],
      str(h["feeds"]))
m = h["text_movement_rated"]
check("text movement uses rated, measured rows only (unplaced and unscored excluded)",
      m["articles"] == 6, str(m))
check("mean |text_shift| is the mean of the absolute shifts", m["mean_abs"] == 2.0, str(m))
check("the share that did not move is reported", m["zero_share"] == round(2 / 6, 4), str(m))

# --- 2. The gate fires on a planted collapse, and only then ------------------
check("a healthy run has no problems", eh.problems(h) == [], str(eh.problems(h)))
collapsed = eh.compute(fixture(direct_full=4, direct_short=6))      # 5/11 = 45%
probs = eh.problems(collapsed)
check("a direct full-body share of 45% (the 2026-09-19..23 regime) fails",
      any("floor" in p for p in probs), str(probs))
check("the floor sits between the measured regimes (45-48% bad, 69-71% healthy)",
      0.48 < eh.FULL_SHARE_FLOOR < 0.69)
empty = {"feeds": {"direct": {"articles": 0}}, "text_movement_rated": {"articles": 0}}
check("a run with no direct articles or no measured shift fails", len(eh.problems(empty)) == 2)

# --- 3. The committed export ---------------------------------------------------
check("frontend/build-data/engine.json is committed", ENGINE_JSON.exists())
if ENGINE_JSON.exists():
    e = json.loads(ENGINE_JSON.read_text(encoding="utf-8"))
    for key in ("run", "thresholds", "feeds", "scoring", "text_movement_rated"):
        check(f"engine.json carries '{key}'", key in e)
    check("its thresholds are the module's",
          e.get("thresholds") == {"full_body_words": eh.FULL_BODY_WORDS,
                                  "headline_words": eh.HEADLINE_WORDS,
                                  "direct_full_share_floor": eh.FULL_SHARE_FLOOR},
          str(e.get("thresholds")))
    s, r = e.get("scoring", {}), e.get("run", {})
    check("text_read + outlet_only = the run's articles",
          s.get("text_read", -1) + s.get("outlet_only", -1) == r.get("articles"))
    f = e.get("feeds", {})
    check("the feed classes sum to the run's articles",
          f.get("direct", {}).get("articles", 0) + f.get("google_news", {}).get("articles", 0)
          == r.get("articles"))

# --- 4. Copy quotes the engine, not a memory of it ----------------------------
import re  # noqa: E402

bounds = (ROOT / "frontend" / "app" / "lib" / "leanBounds.ts").read_text(encoding="utf-8")
lean_src = (ROOT / "pipeline" / "analyzers" / "political_lean.py").read_text(encoding="utf-8")
main_src = (ROOT / "pipeline" / "main.py").read_text(encoding="utf-8")


def ts_const(name):
    m = re.search(rf"export const {name} = (\d+);", bounds)
    return int(m.group(1)) if m else None


def py_const(name):
    m = re.search(rf"^{name} = (\d+)", lean_src, re.M)
    return int(m.group(1)) if m else None


check("leanBounds RATED_DELTA_MAX is political_lean._TEXT_DELTA_MAX",
      ts_const("RATED_DELTA_MAX") == py_const("_TEXT_DELTA_MAX") is not None,
      f"{ts_const('RATED_DELTA_MAX')} vs {py_const('_TEXT_DELTA_MAX')}")
check("leanBounds UNRATED_DELTA_MAX is political_lean._CENTER_TEXT_DELTA_MAX",
      ts_const("UNRATED_DELTA_MAX") == py_const("_CENTER_TEXT_DELTA_MAX") is not None)
gate = re.search(r"if word_count < (\d+):", main_src)
check("leanBounds FULL_TEXT_WORDS is main.py's word-count gate and engine_health's",
      gate and ts_const("FULL_TEXT_WORDS") == int(gate.group(1)) == eh.FULL_BODY_WORDS,
      f"{ts_const('FULL_TEXT_WORDS')} vs {gate and gate.group(1)} vs {eh.FULL_BODY_WORDS}")

src_client = (ROOT / "frontend" / "app" / "sources" / "SourcesClient.tsx").read_text(encoding="utf-8")
# CEO decision B (2026-11-04): the words no longer move political lean
# (delta_max 0, political_lean.py). The two pages that printed how far the words
# moved the score, and the cap on it, now say the lean is the outlet's
# placement. A page that went back to printing a movement or a cap would be
# describing an engine that no longer exists.
check("leanBounds has no text authority left to quote (both caps are 0)",
      ts_const("RATED_DELTA_MAX") == 0 and ts_const("UNRATED_DELTA_MAX") == 0,
      f"{ts_const('RATED_DELTA_MAX')}, {ts_const('UNRATED_DELTA_MAX')}")
press = (ROOT / "frontend" / "app" / "press" / "page.tsx").read_text(encoding="utf-8")
press_code = re.sub(r"/\*[\s\S]*?\*/", "", press)
src_code = re.sub(r"/\*[\s\S]*?\*/", "", src_client)
for name, code in (("/sources", src_code), ("/press", press_code)):
    check(f"{name} prints no text movement and no cap on it",
          "text_movement_rated" not in code and "RATED_DELTA_MAX" not in code,
          "the words do not move the lean, so there is no movement to report")
    check(f"{name} says the words do not move the lean",
          re.search(r"words\s+(?:no longer|do not)\s+move", code) is not None)
# CEO 2026-12-17: /sources keeps the roster size and adds how many outlets
# reported in the latest edition. That number changes every run, so it must
# come from engine.json through engineReportingSources, never from copy.
stats_src = (ROOT / "frontend" / "app" / "lib" / "engineStats.ts").read_text(encoding="utf-8")
check("/sources prints the reporting count from the export (engineReportingSources)",
      "engineReportingSources(engine)" in src_code and "reported in the latest edition" in src_code)
check("/sources writes no reporting count by hand",
      not re.search(r"\d[\d,]*\s*(?:</span>\s*\{\" \"\}\s*)?reported in the latest", src_code)
      and not re.search(r"\d[\d,]*\s+(?:sources\s+|outlets\s+)?(?:active|reporting|reported)\b", src_code))
# CEO 2026-12-25: the home first-visit note keeps the roster size too and puts
# the same measured count beside it, from the same export through the same
# function. The page reads engine.json at build (lib/engineServer.ts) and the
# note prints the count only when it is a number, never a guess.
_fv = (ROOT / "frontend" / "app" / "components" / "FirstVisitNote.tsx").read_text(encoding="utf-8")
_fv_code = re.sub(r"/\*[\s\S]*?\*/", "", _fv)
_home_code = re.sub(r"/\*[\s\S]*?\*/", "",
                    (ROOT / "frontend" / "app" / "page.tsx").read_text(encoding="utf-8"))
_srv = (ROOT / "frontend" / "app" / "lib" / "engineServer.ts").read_text(encoding="utf-8")
check("the home page reads the reporting count from the export (engineReportingSources(loadEngine()))",
      "engineReportingSources(loadEngine())" in _home_code
      and 'join(process.cwd(), "build-data", "engine.json")' in _srv)
check("the home note keeps the roster size from rosterConfig and prints the count beside it",
      "ROSTER_SOURCES_TEXT" in _fv_code and "reported in the latest edition" in _fv_code
      and "reporting.toLocaleString" in _fv_code and 'typeof reporting === "number"' in _fv_code)
check("the home note writes no roster size or reporting count by hand",
      not re.search(r"\d[\d,]*\s*(?:\)|\s)?\s*(?:outlets|sources)?\s*(?:active|reporting|reported)\b", _fv_code)
      and not re.search(r"\b1,?\d{3}\s+(?:outlets|sources)\b", _fv_code))
check("/sources reads engine.json through the one loader",
      "loadEngine()" in (ROOT / "frontend" / "app" / "sources" / "page.tsx").read_text(encoding="utf-8"))
check("engineReportingSources reads run.sources, then the feed classes, else nothing",
      "e?.run?.sources" in stats_src and "feeds?.direct?.sources" in stats_src
      and "feeds?.google_news?.sources" in stats_src and "return null" in stats_src)
if ENGINE_JSON.exists():
    _e = json.loads(ENGINE_JSON.read_text(encoding="utf-8"))
    _f = _e.get("feeds", {})
    _sum = _f.get("direct", {}).get("sources", 0) + _f.get("google_news", {}).get("sources", 0)
    _rs = (_e.get("run") or {}).get("sources")
    check("engine.json's run.sources, where written, is the feed classes' sum",
          _rs is None or _rs == _sum, f"{_rs} vs {_sum}")
    check("the reporting count is a real number (not more than the roster)",
          0 < (_rs if _rs is not None else _sum) <= json.loads(
              (ROOT / "frontend" / "config" / "roster.json").read_text(encoding="utf-8"))["sources"],
          str(_rs if _rs is not None else _sum))
check("/sources restates no measured movement as a literal",
      not re.search(r"\d+(\.\d+)?\s+points on average", src_client))
check("/press restates no engine number as a literal",
      not re.search(r"\d+(\.\d+)?\s+points\b|\b\d+%\s+of them|\bunder \d+ words",
                    press_code), "a hand-written points, share or word-count figure")
check("/press no longer says the words lead",
      not re.search(r"own words\s+lead", press_code))

retired = {
    "frontend/app/components/about/AboutPipeline.tsx": "a full article leans on its words",
    "frontend/app/components/about/beats/BeatSigil.tsx": "so its words carry more",
    "frontend/app/sources/SourcesClient.tsx": "never overrides one that reads against type",
}
for path, phrase in retired.items():
    check(f"retired claim is gone: '{phrase}'",
          phrase not in (ROOT / path).read_text(encoding="utf-8"))

# --- 4c. The public promise (WS1, 2026-12-07) ----------------------------------
# The press boilerplate, under "copy it as written", said Void "scores every
# story on six axes" and that "every score ... carries a written explanation";
# the site's meta description, the manifest and the On Air feed said "six axes"
# and "per-article bias analysis"; /about and the Sigil beat said the lean
# "comes from two things: what the outlet has published before, and what this
# article actually says". None of it was the engine. Since 2026-11-04 lean is
# the outlet's placement and the words do not move it; sensationalism,
# opinion, rigor and framing are read from the words only at FULL_TEXT_WORDS
# or more (64.7% of articles were scored on the outlet alone on 2026-12-06,
# engine.json); and what IS checked against the sources is a summary's
# numbers and quotations (E-13, E-14, cut_confirmed), not every sentence. The
# public copy now leads with that, and these patterns keep the retired claims
# from coming back on any surface a reader or a journalist sees.
RETIRED_PROMISES = [
    (r"\b(?:scor|read|measur|analy[sz])\w*\s+every\s+(?:story|article)\s+on\s+(?:six|6)\s+axes",
     "every story or article read on six axes"),
    (r"\b(?:six|6)\s+axes\s+(?:of\s+bias\s+)?(?:scored\s+|read\s+)?(?:on|for|per)\s+every\s+(?:story|article)",
     "six axes on every story"),
    (r"\bevery\s+(?:story|article)\s+(?:is\s+)?scored\s+(?:for\s+bias\s+)?on\s+(?:six|6)",
     "every story scored on six axes"),
    (r"\bAxes of bias scored on every", "six axes scored on every story (press ledger)"),
    (r"\b(?:six|6)[- ]axis\b[^.]{0,60}\bevery\s+(?:story|article)", "a six-axis engine reading every article"),
    (r"\bper-article bias analysis", "per-article bias analysis"),
    (r"\bwritten explanation", "a written explanation for every score"),
    (r"reasoning behind every score", "the reasoning behind every score"),
    (r"same story always scores the same", "the same story always scores the same way"),
    (r"\b(?:lean|tilt)\b[^.]{0,160}\b(?:two things|both)\b[^.]{0,120}\b(?:article|its words|own words|actually says)",
     "the lean read from the outlet AND the article's words"),
    (r"\breads two things\b", "reads two things (outlet and article)"),
    (r"\bevery other score\b", "every other score read from the words"),
    (r"\bthe rest from the article", "the rest from the article's words"),
    (r"\bthe other (?:bias )?(?:axes|scores) (?:are )?read\b",
     "the other axes read from the words (outlet tracking is not, and short articles are not)"),
    (r"\bwords\s+(?:lead|move the lean|nudge the lean)", "the words move the lean"),
    (r"\bevery\s+(?:sentence|fact|claim)\b[^.]{0,40}\b(?:is |are )?(?:checked|verified|fact-checked)",
     "every sentence or fact checked (only numbers and quotations are)"),
    (r"\bfact-checked\b", "fact-checked (the check reads numbers and quotations)"),
]
_RETIRED_RE = [(re.compile(p, re.I | re.S), why) for p, why in RETIRED_PROMISES]


def _public_text(path: pathlib.Path) -> str:
    """The text a reader can see: comments go, because a comment that quotes a
    retired claim to say why it was retired is not a claim."""
    t = path.read_text(encoding="utf-8")
    if path.suffix in (".ts", ".tsx", ".mjs", ".js"):
        t = re.sub(r"/\*[\s\S]*?\*/", "", t)
        t = re.sub(r"\{/\*[\s\S]*?\*/\}", "", t)
        t = re.sub(r"(?m)^\s*//.*$", "", t)
    elif path.suffix == ".py":
        t = re.sub(r'(?m)^\s*#.*$', "", t)
        t = re.sub(r'"""[\s\S]*?"""', "", t)
        # Adjacent string literals are one sentence on the page or the feed.
        t = re.sub(r'"\s*\n\s*"', "", t)
    # JSX spells apostrophes and joins lines; read it as the browser renders it.
    t = t.replace("&rsquo;", "'").replace("\\u2019", "'").replace('{" "}', " ")
    return re.sub(r"\s+", " ", t)


# What the check reads, exactly (desk review, 2026-12-07): E-13 reads figures
# of two digits or more (grounding.numbers_in: "3 people died" and "three
# people died" yield nothing; "killed 12", "rose 4.5%", "1,200 troops" and,
# since 2026-12-07, "a 30km stretch" are read) and E-14 quotations of four words or more. So a
# sentence that says the numbers or quotations are checked must carry that
# scope in the same sentence, or say what is NOT checked. A short surface says
# only that the summaries are checked against their sources.
_CHECK_SUBJECT = re.compile(r"\b(?:numbers?|figures?|quotes|quotations?|digits)\b", re.I)
_CHECK_VERB = re.compile(r"\bcheck(?:ed|s)\b", re.I)
_CHECK_SCOPE = re.compile(r"two digits|four words|\bnot checked\b", re.I)


def unscoped_check_claims(text: str) -> list[str]:
    out = []
    for sent in re.split(r"(?<=[.?!])\s+|[`\n]", text):
        if (_CHECK_SUBJECT.search(sent) and _CHECK_VERB.search(sent)
                and not _CHECK_SCOPE.search(sent)):
            out.append(f"an unscoped numbers/quotations check claim: {sent.strip()[:90]!r}")
    return out


def retired_promises(text: str) -> list[str]:
    return [why for rx, why in _RETIRED_RE if rx.search(text)] + unscoped_check_claims(text)


# Planted defects: each retired sentence, as it actually shipped, is caught.
_PLANTED = [
    "Void News is an independent daily news reader. It scores every story on six axes: political lean, sensationalism.",
    "Every score is produced by a documented, transparent method and carries a written explanation.",
    "<div className=\"press-stat__l\">Axes of bias scored on every story</div>",
    "An experimental newsroom: free per-article bias analysis across 1,061 sources. Six axes.",
    "reads the day's Opinion whole. Every story scored for bias on six axes. No ads.",
    "The lean behind it comes from two things: what the outlet has published before, and what this article actually says.",
    "Void measures that tilt on six axes. It reads two things: what the outlet has published before, and what this article says.",
    "Political lean is the outlet's placement, and every other score on the six axes is read from the article's own words.",
    "Void measures the spin on six axes: political lean from the outlet's placement, the rest from the article's own words.",
    "The other axes are read from the article's own words once it runs to 150 words.",
    "The reasoning behind every score is shown in the app, and the same story always scores the same way.",
    "Every sentence in the edition is checked against the sources.",
    "Every story is fact-checked before it runs.",
    "Void News reads every article on six axes, by rule-based NLP.",
    "Why Void News exists, how the six-axis bias engine reads every article, and what makes a newsroom.",
    # The unscoped check claims shipped in e87ae403 and withdrawn on desk review.
    "One shared edition of the day's news from 1,061 sources, the same for every reader, with its numbers and quotations checked against the reporting.",
    "One edition for everyone. Numbers and quotes checked.",
    "Before it publishes, the numbers and quotations in its summaries are checked against the articles they were written from.",
    "The numbers and direct quotations in each story's summary are checked against the articles it was written from before the edition is published.",
    "Void ranks the day and checks the numbers and quotations in its summaries against the reporting before it prints.",
    "Experimental. One shared daily edition from 1,061 sources, its numbers and quotations checked against the reporting.",
]
for s in _PLANTED:
    check(f"a planted retired promise is caught: {s[:60]}...", retired_promises(s) != [], s)

# And the sentences that replaced them pass, so the gate cannot be satisfied
# only by saying nothing.
_TRUE = [
    "Figures of two digits or more and quotations of four words or more are checked against the source articles, and a sentence the check finds wrong is cut before the edition runs.",
    "Single-digit and spelled-out numbers, and claims with no figure or quotation, are not checked: it is a check on figures and quotations, not on every claim.",
    "One shared edition of the day's news, the same for every reader, its summaries checked against the reporting they were written from.",
    "One edition for everyone. Checked against its sources.",
    "Every rated outlet is placed on a seven-point left-right roster and its articles take that placement; their words do not move it.",
    "Sensationalism, opinion versus reporting, factual rigor and framing are read from an article's own words once it runs to 150 words.",
    "The lean behind it comes from where the outlets covering the story sit on a seven-point left-right roster.",
    "Void's bias read has six axes, all set by written rules.",
]
for s in _TRUE:
    check(f"a true replacement passes: {s[:60]}...", retired_promises(s) == [],
          str(retired_promises(s)))

PUBLIC_SURFACES = [
    "frontend/app/press/page.tsx",
    "frontend/app/about/page.tsx",
    "frontend/app/sources/SourcesClient.tsx",
    "frontend/app/sources/page.tsx",
    "frontend/app/film/data.ts",
    "frontend/app/layout.tsx",
    "frontend/app/page.tsx",
    "frontend/app/lib/siteMeta.ts",
    "frontend/app/lib/ogCard.tsx",
    "frontend/app/weekly/ogCard.tsx",
    "frontend/app/components/UnifiedOnboarding.tsx",
    "frontend/public/manifest.json",
    "frontend/public/podcast-world.xml",
    "pipeline/briefing/podcast_feed_generator.py",
] + sorted(str(p.relative_to(ROOT)) for p in
           (ROOT / "frontend" / "app" / "components" / "about").rglob("*.tsx"))
for rel in PUBLIC_SURFACES:
    path = ROOT / rel
    if not path.exists():
        continue
    if rel.endswith(".xml"):
        # The served feed: only the channel's own description, never an
        # episode's (episode text is the day's news, not Void's claim).
        m = re.search(r"<channel>.*?<description>(.*?)</description>",
                      path.read_text(encoding="utf-8"), re.S)
        text = m.group(1) if m else ""
    else:
        text = _public_text(path)
    found = retired_promises(text)
    check(f"{rel} makes no retired promise", not found, "; ".join(found))

_press_pub = _public_text(ROOT / "frontend" / "app" / "press" / "page.tsx")
_short = re.search(r"const BOILER_SHORT = `(.*?)`;", _press_pub)
check("the press boilerplate leads with the shared edition",
      _short is not None and re.search(r"one shared edition", _short.group(1)) is not None)
check("and says what is checked, with its scope: figures and quotations, against the articles",
      _short is not None and re.search(r"checked against the articles[^.]*two digits[^.]*four words",
                                       _short.group(1)) is not None)
_long = re.search(r"const BOILER_LONG = `(.*?)`;", _press_pub)
check("the long boilerplate names what is NOT checked",
      _long is not None and "Single-digit and spelled-out numbers" in _long.group(1)
      and "are not checked" in _long.group(1))
check("/press points a journalist at the evidence on /standards",
      'href="/standards"' in _press_pub)
check("/press scopes the check: not every claim",
      "not on every claim" in _press_pub)

# The /about demo (A8, 2026-12-16). DIVERGENT_HEADLINES printed five invented
# headlines under five real mastheads (Reuters, The Guardian, Al Jazeera, Fox
# News, New York Post), with nothing on the page saying no outlet wrote them,
# and told the reader to "drag each headline to where its language actually
# lands": the words placing the lean, against decision B. The chips now carry
# generic labels, a visible "invented" label, and scores on the roster rungs.
_film = (ROOT / "frontend" / "app" / "film" / "data.ts").read_text(encoding="utf-8")
_ROSTER_NAMES = sorted({s["name"] for s in json.loads(
    (ROOT / "data" / "sources.json").read_text(encoding="utf-8")) if s.get("name")})
_RUNGS = {10, 20, 35, 50, 65, 80, 90}


def demo_problems(src: str) -> list[str]:
    m = re.search(r"export const DIVERGENT_HEADLINES\b[^=]*=\s*\[(.*?)\n\];", src, re.S)
    if not m:
        return ["DIVERGENT_HEADLINES not found"]
    block = m.group(1)
    out = [f"a roster outlet's name in the demo: {n!r}" for n in _ROSTER_NAMES
           if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", block)]
    out += [f"a chip score off the roster rungs: {s}" for s in
            map(int, re.findall(r"leanScore:\s*(\d+)", block)) if s not in _RUNGS]
    if not re.search(r"export const DIVERGENT_HEADLINES_LABEL\s*=\s*\n?\s*\"[^\"]*\binvented\b",
                     src):
        out.append("no visible label saying the headlines are invented")
    pub = _public_text_str(src)
    if re.search(r"\blanguage\b[^.]{0,80}\blands?\b|\bwords choose a side\b", pub, re.I):
        out.append("a claim that the headline's language places the lean")
    return out


def _public_text_str(t: str) -> str:
    t = re.sub(r"/\*[\s\S]*?\*/", "", t)
    t = re.sub(r"(?m)^\s*//.*$", "", t)
    return re.sub(r"\s+", " ", t.replace("&rsquo;", "'"))


_demo = demo_problems(_film)
check("/about demo: no roster masthead, rung scores, labelled invented, no 'language lands'",
      not _demo, "; ".join(_demo))
_beat_void = (ROOT / "frontend" / "app" / "components" / "about" / "beats"
              / "BeatVoid.tsx").read_text(encoding="utf-8")
check("BeatVoid renders the invented-headlines label",
      "{DIVERGENT_HEADLINES_LABEL}" in _beat_void)
check("BeatVoid makes no 'language lands' or 'words choose a side' claim",
      not re.search(r"\blanguage\b[^.]{0,80}\blands?\b|\bwords choose a side\b",
                    re.sub(r"\s+", " ", _beat_void), re.I))
# Planted: the shipped demo is caught on every count.
_PLANTED_DEMO = '''export const DIVERGENT_HEADLINES: DivergentHeadline[] = [
  { outlet: "Reuters", lean: "Center", leanScore: 50, headline: "x" },
  { outlet: "New York Post", lean: "Right", leanScore: 74, headline: "y" },
];
const B = "Drag each headline to where its language actually lands, and watch.";'''
_pd = demo_problems(_PLANTED_DEMO)
check("a planted demo with real mastheads is caught",
      any("'Reuters'" in p for p in _pd) and any("'New York Post'" in p for p in _pd), str(_pd))
check("a planted off-rung chip score is caught", any(": 74" in p for p in _pd), str(_pd))
check("a planted 'language lands' claim is caught", any("language" in p for p in _pd), str(_pd))
check("a planted demo with no invented label is caught", any("invented" in p for p in _pd), str(_pd))

# --- 4b. The export the pipeline runs actually writes engine.json -------------
check("a stale engine.json is refused by the floor",
      eh.stale({"run": {"newest_fetch": "2026-09-25 16:12:17"}}, "2026-09-26 15:17:45") != [])
check("a current engine.json is accepted",
      eh.stale({"run": {"newest_fetch": "2026-09-26 15:17:45"}}, "2026-09-26 15:17:45") == [])
_wf = (ROOT / ".github" / "workflows" / "pipeline.yml").read_text(encoding="utf-8")
_only = re.findall(r"VOID_EXPORT_ONLY:\s*([\w,]+)", _wf)
check("every VOID_EXPORT_ONLY list in pipeline.yml includes engine",
      _only and all("engine" in x.split(",") for x in _only), str(_only))
check("the floor step has the state DB, so it can detect a stale file",
      re.search(r"Engine health floor.*?VOID_SQLITE_PATH: pipeline_state\.db.*?--floors",
                _wf, re.S) is not None)

# --- 5. The pipeline runs the floor after it commits, not before ---------------
wf = (ROOT / ".github" / "workflows" / "pipeline.yml").read_text(encoding="utf-8")
i_commit = wf.find("- name: Commit refreshed static data to main")
i_floor = wf.find("tests/test_engine_health.py --floors")
check("pipeline.yml runs the floor check", i_floor > 0)
check("and runs it after the data commit, so a bad day still ships the paper",
      i_commit > 0 and i_floor > i_commit)

# --- 6. Runtime and the flash meter (P2-1, P2-12, rev 85) ---------------------
def run_fixture(duration_s, metrics):
    c = fixture(direct_full=6, direct_short=2)
    c.execute("""create table pipeline_runs (id text, started_at text, completed_at text,
                 status text, duration_seconds real, llm_metrics text)""")
    c.execute("insert into pipeline_runs values ('old', '2026-09-24 11:00:00', "
              "'2026-09-24T13:00:00+00:00', 'completed', 9999, '{}')")
    c.execute("insert into pipeline_runs values ('r1', '2026-09-25 11:00:00', "
              "'2026-09-25T13:00:00+00:00', 'completed', ?, ?)",
              (duration_s, json.dumps(metrics)))
    c.execute("insert into pipeline_runs values ('live', '2026-09-26 11:00:00', null, "
              "'running', null, null)")
    return eh.compute(c)


flash = "gemini-2.5-flash"
usage = {"requests_by_model": {flash: 14, "gemini-2.5-flash-lite": 52},
         "calls_by_model": {flash: 12, "gemini-2.5-flash-lite": 50},
         "uncounted_calls_by_model": {"gemini-2.5-flash-lite": 3},
         "flash_model": flash, "lite_model": "gemini-2.5-flash-lite"}
h6 = run_fixture(95 * 60, {"phases": {"scrape": 1200.0, "rerank": 120.0}, "gemini_usage": usage})
check("engine.json carries the newest completed run's runtime, in minutes",
      h6.get("runtime", {}).get("total_minutes") == 95.0
      and h6["runtime"].get("run_id") == "r1", str(h6.get("runtime")))
check("and its phases, in minutes",
      h6["runtime"].get("phases_minutes") == {"scrape": 20.0, "rerank": 2.0},
      str(h6["runtime"].get("phases_minutes")))
check("the meter reports requests by model, retries and count_call=False included",
      h6.get("llm", {}).get("flash_requests") == 14
      and h6["llm"]["requests_by_model"]["gemini-2.5-flash-lite"] == 52, str(h6.get("llm")))
check("a healthy runtime and meter raise nothing",
      eh.budget_problems(h6) == [] and eh.budget_warnings(h6) == [])
check("a run over 150 minutes fails",
      any("150-minute" in p for p in eh.problems(run_fixture(151 * 60, {}))))
slow = run_fixture(120 * 60, {})
check("a run between 110 and 150 minutes warns and does not fail",
      eh.budget_problems(slow) == [] and len(eh.budget_warnings(slow)) == 1)
check("the ceilings are the plan's", (eh.RUNTIME_WARN_MINUTES, eh.RUNTIME_FAIL_MINUTES) == (110, 150))
over = dict(usage, requests_by_model={flash: 21})
check("21 flash requests in a run fails",
      any("flash" in p for p in eh.budget_problems(run_fixture(60 * 60, {"gemini_usage": over}))))
near = dict(usage, requests_by_model={flash: 19})
nh = run_fixture(60 * 60, {"gemini_usage": near})
check("19 flash requests warns and does not fail",
      eh.budget_problems(nh) == [] and len(eh.budget_warnings(nh)) == 1)
check("the flash gate is the free tier's 20 a day, warning over 18",
      (eh.FLASH_DAILY_CAP, eh.FLASH_WARN) == (20, 18))
legacy = run_fixture(100 * 60, {"summaries_total": 35})
check("a run from before rev 85 (no phases, no meter) is tolerated",
      legacy["runtime"]["phases_minutes"] == {} and "llm" not in legacy
      and eh.budget_problems(legacy) == [], str(legacy.get("runtime")))
check("a DB with no pipeline_runs table is tolerated", "runtime" not in h)
pcw = run_fixture(60 * 60, {"phrase_counts": {"halted": False, "projection_warn": True,
                                              "days_to_ceiling": 9.5, "daily_gain": 420000,
                                              "ceiling": 8000000}})
check("phrase_counts under two weeks from its ceiling warns and does not fail",
      eh.budget_problems(pcw) == [] and any("phrase_counts" in w for w in eh.budget_warnings(pcw)))
pch = run_fixture(60 * 60, {"phrase_counts": {"halted": True, "ceiling": 8000000}})
check("phrase_counts halted at its ceiling fails",
      any("HALTED" in p for p in eh.budget_problems(pch)))
check("an engine.json without the blocks raises nothing",
      eh.budget_problems({}) == [] and eh.budget_warnings({}) == [])
# A9: the fetch's 429s reach engine.json, read defensively
rl_raw = {"http_429": 6, "recovered": 6, "failed": 0, "over_budget": 0, "concurrency": 4,
          "by_group": {"google_news": 5, "townnews_search": 1},
          "feeds_by_group": {"google_news": 301, "townnews_search": 17}}
hr = run_fixture(60 * 60, {"rate_limits": rl_raw})
check("engine.json carries the run's 429 count, per group, and how many the retry recovered",
      hr.get("rate_limits", {}).get("http_429") == 6 and hr["rate_limits"]["by_group"] == rl_raw["by_group"]
      and hr["rate_limits"]["recovered"] == 6 and hr["rate_limits"]["concurrency"] == 4, str(hr.get("rate_limits")))
check("429s the retry recovered raise nothing",
      eh.budget_problems(hr) == [] and eh.budget_warnings(hr) == [])
hf = run_fixture(60 * 60, {"rate_limits": dict(rl_raw, recovered=4, failed=2)})
check("a feed still refused after the retry warns and fails nothing",
      eh.budget_problems(hf) == [] and any("429" in w for w in eh.budget_warnings(hf)), str(eh.budget_warnings(hf)))
check("a run from before A9 has no rate_limits block", "rate_limits" not in h6 and "rate_limits" not in legacy)
for bad in ("6", ["x"], {"http_429": "lots", "by_group": "google", "failed": -3}, {}):
    try:
        hb = run_fixture(60 * 60, {"rate_limits": bad})
        blk = hb.get("rate_limits")
        ok = (blk is None if not isinstance(bad, dict) or not bad
              else blk["http_429"] == 0 and blk["by_group"] == {} and blk["failed"] == 0)
        ok = ok and eh.budget_problems(hb) == [] and isinstance(eh.format_summary(hb), str)
    except Exception as exc:  # noqa: BLE001
        ok, blk = False, exc
    check(f"a malformed rate_limits record ({bad!r}) is read without error", ok, str(blk))
check("a rate_limits block that is not a dict in engine.json raises nothing",
      eh.budget_warnings({"rate_limits": "x"}) == [] and eh.budget_warnings({"rate_limits": None}) == [])
if ENGINE_JSON.exists():
    e = json.loads(ENGINE_JSON.read_text(encoding="utf-8"))
    if "runtime" in e:
        check("a committed runtime block is well formed",
              isinstance(e["runtime"].get("phases_minutes"), dict)
              and "total_minutes" in e["runtime"])
    if "llm" in e:
        check("a committed llm block names the flash model and its count",
              isinstance(e["llm"].get("flash_requests"), int) and e["llm"].get("flash_model"))

_main = (ROOT / "pipeline" / "main.py").read_text(encoding="utf-8")
check("main.py records phase timings and the meter into llm_metrics",
      '"phases": phase_durations(_PHASE_MARKS' in _main and '"gemini_usage": _gemini_usage' in _main)
check("main.py records the fetch's 429s into llm_metrics (A9)",
      '"rate_limits": _rate_limits' in _main and "rate_limit_report" in _main)
_gc = (ROOT / "pipeline" / "summarizer" / "gemini_client.py").read_text(encoding="utf-8")
check("gemini_client sends every request through the meter (one generate_content call site)",
      _gc.count("generate_content(") == 1 and "def _send(" in _gc)

if failures:
    print(f"\nFAIL  {len(failures)} engine-health check(s)")
    sys.exit(1)
print("\nPASS  the engine's input is measured, and a collapse in it cannot pass silently")
