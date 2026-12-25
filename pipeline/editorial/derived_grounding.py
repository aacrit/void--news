"""Ground the derived products against the cards they were written from.

WHY. The TL;DR, the Opinion and the On Air script are written AFTER every card
check has run, by a model handed the finished cards, and nothing read them
against those cards. The edition of 2026-10-01 shipped, in those three
products alone (audit 1, items 1, 2, 4, 5 and 9):

  * "a 20 percent reduction ... This follows 10 percent cuts last year,
    totaling a 20 percent reduction": the brief stacked a consensus point onto
    the card's sentence and a listener heard thirty;
  * "would cost Scottish pensioners £1,000 per year": no source carries it
    (the card says £4 billion, nearly £2,000 a pensioner);
  * "released on police bail just two days later": the source says a day
    earlier;
  * "those who clung to the woke department would be purged": the speaker
    said "no longer work here";
  * a Renee Good paragraph that ended on another card's story.

E-13 and E-14 never saw any of it, because they run on cards.

WHAT THIS DOES. A deterministic pass, per paragraph, mapped to the cluster the
paragraph is about. Every number, quotation, multi-word proper name, weekday,
date and interval phrase must appear in THAT cluster's text (title, summary,
consensus and divergence points: what the writer was handed). A sentence that
fails is CUT, never regenerated: the flash tier is capped at 20 requests a
day, and a cut is silence where a rewrite is another unverified sentence.
Every cut is logged with its reason.

Also cut, because each is a class that shipped:
  * a figure that contradicts its own sentence: a total that is not the sum
    of the parts it names (the stacked 20 percent);
  * reported speech that starts by lifting a quotation and ends somewhere the
    quotation never went (the "purged" kicker);
  * a hedge standing in for attribution on a reputational claim (E-15, which
    is advisory on cards and BLOCKING here);
  * in the TL;DR, a sentence about a different cluster's story inside a
    paragraph (one story per paragraph): moved to its own paragraph when that
    story has none, cut when it does.

Radio numbers are words ("twenty percent", "almost four billion dollars"), so
spoken numbers are read as values, and a hedged or spoken figure may round.

Pure: no I/O, no model, no network. Imported by the brief and radio
generators, tested in tests/test_brief_grounding.py.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, NamedTuple

try:
    from . import grounding as G
    from . import standard as std
except ImportError:  # pragma: no cover - loaded as top-level modules
    import grounding as G  # type: ignore[no-redef]
    import standard as std  # type: ignore[no-redef]


class Cut(NamedTuple):
    product: str
    sentence: str
    reason: str

    def __str__(self) -> str:  # pragma: no cover - display only
        return f"[{self.product}] cut ({self.reason}): {self.sentence[:110]}"


# ---------------------------------------------------------------------------
# Spoken numbers
# ---------------------------------------------------------------------------
_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000,
           "billion": 1_000_000_000, "trillion": 1_000_000_000_000}
_FRACTIONS = {"half": 0.5, "quarter": 0.25, "three-quarter": 0.75,
              "three-quarters": 0.75, "quarters": 0.25}
_HEDGES = frozenset("about almost nearly roughly around some approximately "
                    "over under than just close".split())
_SUFFIX_SCALE = {"bn": 1e9, "b": 1e9, "m": 1e6, "mn": 1e6, "k": 1e3, "tn": 1e12,
                 "trn": 1e12}


class Value(NamedTuple):
    value: float
    text: str
    hedged: bool
    spoken: bool


def _word_tokens(text: str) -> list[str]:
    t = (text or "").lower().replace("’", "'")
    t = t.replace("three-quarters", "threequarters").replace("three-quarter", "threequarter")
    t = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", t)
    t = t.replace("threequarters", "three-quarters").replace("threequarter", "three-quarter")
    return re.findall(r"[a-z][a-z'-]*|\d[\d,]*(?:\.\d+)?|[%$£€]", t)


def spoken_values(text: str) -> list[Value]:
    """Numbers written as words, as values: "twenty-seven" 27, "four billion"
    4e9, "three and three-quarter percent" 3.75, "four point two" 4.2."""
    toks = _word_tokens(text)
    out: list[Value] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if t not in _UNITS and t not in _TENS:
            i += 1
            continue
        start = i
        total, current = 0.0, 0.0
        seen_any = False
        while i < len(toks):
            w = toks[i]
            if w in _UNITS:
                current += _UNITS[w]
            elif w in _TENS:
                current += _TENS[w]
            elif w == "hundred" and seen_any:
                current = (current or 1) * 100
            elif w in ("thousand", "million", "billion", "trillion") and seen_any:
                total += (current or 1) * _SCALES[w]
                current = 0.0
            elif w == "and" and seen_any and i + 1 < len(toks) and (
                    toks[i + 1] in _UNITS or toks[i + 1] in _TENS
                    or toks[i + 1] in ("a", "one", "three-quarter", "three-quarters")):
                # "three and three-quarter", "a hundred and twelve"
                if i + 1 < len(toks) and toks[i + 1] in ("a",) and i + 2 < len(toks) \
                        and toks[i + 2] in _FRACTIONS:
                    current += _FRACTIONS[toks[i + 2]]
                    i += 3
                    break
                if toks[i + 1] in ("three-quarter", "three-quarters"):
                    current += 0.75
                    i += 2
                    break
                if i + 2 < len(toks) and toks[i + 1] in _UNITS and toks[i + 2] in _FRACTIONS:
                    current += _UNITS[toks[i + 1]] * _FRACTIONS[toks[i + 2]] \
                        if toks[i + 2] != "half" else 0.5
                    i += 3
                    break
            elif w == "point" and seen_any and i + 1 < len(toks) and toks[i + 1] in _UNITS:
                digits = ""
                j = i + 1
                while j < len(toks) and toks[j] in _UNITS and _UNITS[toks[j]] < 10:
                    digits += str(_UNITS[toks[j]])
                    j += 1
                current += float("0." + digits) if digits else 0
                i = j
                break
            else:
                break
            seen_any = True
            i += 1
        value = total + current
        # A scale word after a decimal: "four point two billion".
        if i < len(toks) and toks[i] in ("thousand", "million", "billion", "trillion"):
            value *= _SCALES[toks[i]]
            i += 1
        prev = toks[start - 1] if start > 0 else ""
        out.append(Value(value, " ".join(toks[start:i]), prev in _HEDGES, True))
    return out


_DIGIT_VALUE_RE = re.compile(
    r"(?P<num>\b\d[\d,]*(?:\.\d+)?)(?P<suf>bn|b|mn|m|k|tn|trn)?\b\s*"
    r"(?P<scale>thousand|million|billion|trillion)?", re.I)


def digit_values(text: str) -> list[Value]:
    """Numbers written in digits, with a scale word or suffix applied."""
    out: list[Value] = []
    toks = (text or "").lower().split()
    for m in _DIGIT_VALUE_RE.finditer(text or ""):
        raw = m.group("num").replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        suf = (m.group("suf") or "").lower()
        scale = (m.group("scale") or "").lower()
        if suf in _SUFFIX_SCALE:
            v *= _SUFFIX_SCALE[suf]
        if scale:
            v *= _SCALES[scale]
        before = (text or "")[:m.start()].lower().split()
        prev = before[-1] if before else ""
        out.append(Value(v, m.group(0).strip(), prev in _HEDGES or prev in
                         ("than",), False))
    del toks
    return out


def _in_scope(v: Value) -> bool:
    """The same scope as E-13: two digits or more, a decimal, or a scale."""
    if v.value != int(v.value):
        return True
    return abs(v.value) >= 10


def values_of(text: str) -> list[Value]:
    return [v for v in digit_values(text) + spoken_values(text) if _in_scope(v)]


# ---------------------------------------------------------------------------
# The cluster's evidence
# ---------------------------------------------------------------------------
def cluster_text(cluster: dict[str, Any] | str) -> str:
    """What the writer was handed for one story, one passage per line.

    The points read here are the ones that PASSED. Stage 2 (8d.3, rev 86) runs
    E-13, E-14 and E-16 on every consensus and divergence point against the
    card's own evidence and writes back only the survivors, and the brief and
    radio read their rows after that write. So a point is evidence here only
    once a check has had the chance to drop it: before rev 86 an unsourced
    number in a point became an anchor that let the same number through the
    TL;DR. E-16 needs no evidence, so it is also re-run here, and a point that
    opens on another story is never evidence for this one.
    """
    if isinstance(cluster, str):
        return cluster
    parts = [cluster.get("title"), cluster.get("summary")]
    for k in std.POINT_FIELDS:
        for p in std.as_points(cluster.get(k)):
            text = std.point_text(p)
            if text.strip() and not std.e16_topic_shift(text.strip()):
                parts.append(text)
    if cluster.get("_source_text"):
        parts.append(str(cluster["_source_text"]))
    return "\n".join(str(p).strip() for p in parts if p and str(p).strip())


class Evidence:
    """One cluster's text, answering the questions this pass asks."""

    def __init__(self, cluster: dict[str, Any] | str):
        self.text = cluster_text(cluster)
        self.index = G.TextIndex(self.text)
        self.folded = _norm_names(self.text)
        self.values = [v.value for v in digit_values(self.text) + spoken_values(self.text)]
        self.sentences = [s for p in self.text.split("\n") for s in _sentences(p)]
        self.quotes = [_fold_words(q) for q in std._QUOTE_RE.findall(self.text)]
        self.stems = std.title_word_stems(self.text)
        self.entities = _entities(self.text)
        self.cid = None if isinstance(cluster, str) else (
            cluster.get("id") or cluster.get("_db_id"))
        self.gate = _CARD_GATES.get(str(self.cid)) if self.cid else None

    def has_value(self, v: Value) -> bool:
        for s in self.values:
            if abs(s - v.value) <= 1e-9 * max(1.0, abs(s)):
                return True
        if v.hedged or v.spoken:
            # A spoken or hedged figure rounds: "almost four billion" for 3.9bn.
            for s in self.values:
                if s and abs(s - v.value) <= 0.1 * abs(s):
                    return True
        return False


def _fold_words(text: str) -> list[str]:
    return G.words_of(text)


def _norm_names(text: str) -> str:
    t = (text or "").replace("’", "'")
    t = re.sub(r"\b([A-Z])-(?=[A-Z]\b)", r"\1", t)   # spoken "F-B-I" -> "FBI"
    t = re.sub(r"'s\b", "", t.lower())
    t = t.replace(".", "")
    return re.sub(r"\s+", " ", t)


# ---------------------------------------------------------------------------
# Checks, each returning a reason or None
# ---------------------------------------------------------------------------
def _collapse_spelled(text: str) -> str:
    """"the U-S", "N-A-T-O" -> "the US", "NATO" (radio's spoken initialisms)."""
    return re.sub(r"\b(?:[A-Z]-)+[A-Z]\b", lambda m: m.group(0).replace("-", ""), text)


def check_numbers(sent: str, ev: Evidence) -> str | None:
    for v in values_of(sent):
        if not ev.has_value(v):
            return f"number {v.text!r} is not in this story's text"
    return None


_TOTAL_CUE = re.compile(
    r"\b(?:totall?ing|in total|a total of|bringing the total to|for a total of|"
    r"for a combined|combined total of|altogether)\b", re.I)
_ANAPHOR = re.compile(r"^\W*(?:this|that|it|these|the move|the cut)\b", re.I)
_PCT = re.compile(r"(?:%|\bper ?cent\b)", re.I)


def _unit_values(sent: str) -> list[tuple[float, str]]:
    """(value, unit) for each number; unit is 'pct' or ''."""
    out = []
    for v in digit_values(sent) + spoken_values(sent):
        end = sent.lower().find(v.text.split()[-1]) if v.text else -1
        tail = sent[end:end + len(v.text) + 12] if end >= 0 else ""
        out.append((v.value, "pct" if _PCT.search(tail) else ""))
    return out


def check_total(sent: str, prev: str | None) -> str | None:
    """A stated total must be the sum of the parts the sentence stacks on it."""
    m = _TOTAL_CUE.search(sent)
    if not m:
        return None
    after = sent[m.end():]
    totals = _unit_values(after)
    if not totals:
        return None
    total, unit = totals[0]
    parts = [v for v, u in _unit_values(sent[:m.start()]) if u == unit]
    if prev and _ANAPHOR.match(sent):
        parts = [v for v, u in _unit_values(prev) if u == unit] + parts
    if len(parts) < 2:
        return None
    if abs(sum(parts) - total) > 1e-6 * max(1.0, abs(total)):
        return (f"states a total of {total:g} after parts that sum to "
                f"{sum(parts):g}")
    return None


_NUMBER_WORDS = {w: str(v) for w, v in list(_UNITS.items()) + list(_TENS.items())}
# A name made only of these is a title or a body ("U.S. Defense Secretary" for
# "Secretary of Defense"), not a name the writer could have invented.
_TITLE_WORDS = frozenset("""
us uk eu un usa us-led british american european russian chinese defense
defence secretary minister prime president vice deputy foreign state
department ministry office general attorney chief army navy air force
house senate congress parliament government federal national supreme court
senator senators lawmaker governor mayor ambassador spokesperson spokesman
spokeswoman official officials
""".split())
# Long and short forms of the same name.
_ALIASES = (("united kingdom", "uk"), ("united states", "us"),
            ("european union", "eu"), ("united nations", "un"))


def _name_variants(key: str) -> list[str]:
    """The name as written, with number words as digits ("Falcon Nine"), with
    a hyphenated modifier dropped ("Iran-backed Houthi"), and in its long or
    short form ("United Kingdom", "UK")."""
    key = " ".join(t for t in key.split() if t not in ("mr", "mrs", "ms", "dr"))
    out = [key]
    digits = " ".join(_NUMBER_WORDS.get(t, t) for t in key.split())
    out.append(digits)
    bare = " ".join(t for t in key.split() if not re.search(r"-[a-z]", t))
    if bare and bare != key:
        out.append(bare)
    for long, short in _ALIASES:
        for v in list(out):
            if long in v:
                out.append(v.replace(long, short))
            if re.search(rf"\b{short}\b", v):
                out.append(re.sub(rf"\b{short}\b", long, v))
    return list(dict.fromkeys(v for v in out if v))


def check_names(sent: str, ev: Evidence) -> str | None:
    for nm in G.proper_names(_collapse_spelled(sent)):
        # A leading "To" is a preposition, not part of the name ("To
        # Washington, where ..." read as the name "to washington", 12-22).
        nm = re.sub(r"^to\s+", "", nm)
        if not nm:
            continue
        key = _norm_names(nm)
        toks = [t for t in key.split() if t not in ("mr", "mrs", "ms", "dr")]
        if all(t in _TITLE_WORDS for t in toks):
            continue
        # A title in front of a name is the writer's ("Secretary Hegseth" for
        # "Secretary of Defense Pete Hegseth"): the name is what must be sourced.
        core = " ".join(toks[next((i for i, t in enumerate(toks)
                                   if t not in _TITLE_WORDS), 0):])
        if any(re.search(r"\b" + re.escape(v) + r"\b", ev.folded)
               for v in _name_variants(key) + _name_variants(core)):
            continue
        if len(toks) < 2:
            continue
        toks = key.split()
        # The weekly rule: the last two words as a phrase and every word on its
        # own ("United States President Donald Trump" against a record that
        # says "President Donald Trump" and "United States").
        tail = " ".join(toks[-2:])
        if tail in ev.folded and all(re.search(r"\b" + re.escape(t) + r"\b", ev.folded)
                                     for t in toks):
            continue
        return f"name {nm!r} is not in this story's text"
    return None


_WEEKDAY = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
_MONTHS = ("january february march april may june july august september october "
           "november december").split()
_MONTH_DAY = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2})\b", re.I)
_INTERVAL = re.compile(
    r"\b(a|an|one|two|three|four|five|six|seven|eight|nine|ten|\d+|several|a few)\s+"
    r"(hours?|days?|weeks?|months?|years?)\s+(later|earlier|before|after|ago|"
    r"previously|beforehand)\b", re.I)
_NUM_WORD = {"a": "1", "an": "1", "one": "1", "two": "2", "three": "3", "four": "4",
             "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
             "ten": "10"}


def _interval_key(m: re.Match) -> str:
    n = _NUM_WORD.get(m.group(1).lower(), m.group(1).lower())
    unit = m.group(2).lower().rstrip("s")
    return f"{n} {unit} {m.group(3).lower()}"


def _weekdays_of_dates(text: str) -> set[str]:
    """Weekdays of the month-day dates a text states, in the year it names
    (or the current year), so "on Thursday" is read as "on October 1"."""
    import datetime as _dt
    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", text or "")]
    year = max(years) if years else _dt.datetime.now(_dt.timezone.utc).year
    out = set()
    for m in _MONTH_DAY.finditer(text or ""):
        try:
            d = _dt.date(year, _MONTHS.index(m.group(1).lower()) + 1, int(m.group(2)))
        except ValueError:
            continue
        out.add(d.strftime("%A").lower())
    return out


def check_dates(sent: str, ev: Evidence) -> str | None:
    low = ev.text.lower()
    implied = None
    for m in _WEEKDAY.finditer(sent):
        if m.group(1).lower() in low:
            continue
        if implied is None:
            implied = _weekdays_of_dates(ev.text)
        if m.group(1).lower() not in implied:
            return f"weekday {m.group(1)!r} is not in this story's text"
    for m in _MONTH_DAY.finditer(sent):
        month, day = m.group(1).lower(), m.group(2)
        if not re.search(rf"\b{month}\s+{day}\b|\b{day}\s+{month}\b", low):
            return f"date {m.group(0)!r} is not in this story's text"
    have = {_interval_key(m) for m in _INTERVAL.finditer(ev.text)}
    for m in _INTERVAL.finditer(sent):
        if _interval_key(m) not in have:
            return f"interval {m.group(0)!r} is not in this story's text"
    return None


# A length of time written as an adjective: "nine-month-old war", "two-year
# deal", "a 90-day pause", "nine months of calm". The noun is what the length
# measures, and the sources must measure THAT noun. 2026-11-18's Opinion
# headline read "The Strait Of Hormuz Claims A Nine Month Calm" against five
# outlets saying "the nine-month-old war": the number was sourced, so
# check_numbers passed it, and the nine months had moved from the war to the
# calm that the war interrupted.
_DURATION = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"\d+(?:\.\d+)?)[- ](hour|day|week|month|year)s?"
    r"(?:[- ](?:old|long))?(?:\s+of)?[- ]([a-z]+)\b", re.I)
_DURATION_NUM = {**_NUM_WORD, "eleven": "11", "twelve": "12"}
# Words that can follow the length without being what it measures.
_DURATION_SKIP = frozenset("""
a an the and or but to in on at by for from with as its their his her ago
later earlier before after since ended ending period span stretch
""".split())


def _durations(text: str) -> list[tuple[str, str]]:
    out = []
    for m in _DURATION.finditer(text or ""):
        noun = m.group(3).lower()
        if noun in _DURATION_SKIP:
            continue
        n = _DURATION_NUM.get(m.group(1).lower(), m.group(1).lower())
        out.append((f"{n} {m.group(2).lower()}", noun.rstrip("s")))
    return out


def check_duration_noun(sent: str, ev: Evidence) -> str | None:
    """A length of time the sources give to one thing, written onto another.

    Judged only when the sources state the same length: a length they never
    state is check_numbers' to refuse. A noun the sources pair with that
    length in any of its forms passes, so "nine-month conflict" stands where
    a card already says it of this war.
    """
    have: dict[str, set[str]] = {}
    for key, noun in _durations(ev.text):
        have.setdefault(key, set()).add(noun)
    for key, noun in _durations(sent):
        if key in have and noun not in have[key]:
            return (f"the sources give {key} to {sorted(have[key])[0]!r}, "
                    f"not to {noun!r}")
    return None


HEADLINE_MAX_WORDS = 20


# A number on another verb (A1, 2026-12-25; 12-20 plan gate 1). The 12-20
# Opinion said police were "hospitalizing forty-three injured officers"; the
# card said rioters injured 43 officers, 13 of whom went to hospital. 43 is in
# the story, so check_numbers passed: the number existed, on another verb.
# For each number in scope, the nearest outcome word within three tokens on
# each side (not across another number or "and") names its family; a story
# sentence carrying that number must carry a word of the same family near it
# (eight tokens, not across another number), or the sentence is cut. A tie
# asks every family it names.
_OUTCOME_FAMILIES = (
    ("killed", re.compile(r"^(?:kill|dead|die[sd]?$|dying|death|fatal)")),
    ("injured", re.compile(r"^(?:injur|wound|hurt)")),
    ("hospitalized", re.compile(r"^hospital")),
    ("arrested", re.compile(r"^(?:arrest|detain|detention)")),
    ("evacuated", re.compile(r"^evacuat")),
    ("displaced", re.compile(r"^displac")),
    ("missing", re.compile(r"^missing$")),
)
_NUM_WORDS = set(_UNITS) | set(_TENS) | {"hundred", "thousand", "million", "billion",
                                         "trillion"}


def _family(tok: str) -> str | None:
    for name, rx in _OUTCOME_FAMILIES:
        if rx.match(tok):
            return name
    return None


def _number_spans(toks: list[str]) -> list[tuple[int, int, float]]:
    """(start, end, value) of each number in scope, digits or words."""
    out = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if t[0].isdigit():
            try:
                v = float(t.replace(",", ""))
            except ValueError:
                v = None
            if v is not None and (v != int(v) or v >= 10):
                out.append((i, i + 1, v))
            i += 1
            continue
        if t in _UNITS or t in _TENS:
            j = i
            while j < len(toks) and (toks[j] in _NUM_WORDS or (
                    toks[j] == "and" and j + 1 < len(toks) and toks[j + 1] in _NUM_WORDS
                    and j > i and toks[j - 1] in ("hundred", "thousand"))):
                j += 1
            vals = spoken_values(" ".join(toks[i:j]))
            if vals and _in_scope(vals[0]):
                out.append((i, j, vals[0].value))
            i = j
            continue
        i += 1
    return out


def _families_near(toks, spans, k, reach, stop_and):
    """Outcome families nearest the k-th number span, within `reach` tokens."""
    s, e, _v = spans[k]
    starts = {a for a, _b, _x in spans} | {b - 1 for _a, b, _x in spans}
    found: dict[str, int] = {}
    for direction in (-1, 1):
        i = s - 1 if direction < 0 else e
        d = 1
        while 0 <= i < len(toks) and d <= reach:
            t = toks[i]
            if i in starts or (stop_and and t == "and"):
                break
            fam = _family(t)
            if fam:
                found[fam] = min(d, found.get(fam, d))
                break
            i += direction
            d += 1
    return found


def check_predicate(sent: str, ev: Evidence) -> str | None:
    toks = _word_tokens(sent)
    spans = _number_spans(toks)
    for k, (_s, _e, v) in enumerate(spans):
        near = _families_near(toks, spans, k, 3, True)
        if not near:
            continue
        best = min(near.values())
        want = {f for f, d in near.items() if d == best}
        carrying = []
        for es in ev.sentences:
            et = _word_tokens(es)
            esp = _number_spans(et)
            for j, (_a, _b, ev_v) in enumerate(esp):
                if abs(ev_v - v) <= 1e-9 * max(1.0, abs(v)):
                    carrying.append(set(_families_near(et, esp, j, 8, False)))
        if not carrying:
            continue  # check_numbers reads a number the story does not carry
        if not any(want <= fams for fams in carrying):
            return (f"number {v:g} is said beside {'/'.join(sorted(want))}, and no "
                    f"story sentence carrying it says so")
    return None


def check_headline(headline: str, ev: Evidence) -> str | None:
    """The first reason a headline cannot ship against its story, or None.

    A headline is one claim, and title case: every word is capitalised, so
    check_names (which reads a capitalised run as a name) would refuse every
    headline, and is not run. The rest of the sentence checks are, plus the
    duration check, which a headline needs most because it compresses.
    """
    text = (headline or "").strip()
    if not text:
        return None
    # 2026-11-16's Opinion "headline" was the first paragraph of its body
    # (86 words, four sentences), served as the title on the page and spoken
    # as the segment's title.
    words = len(text.split())
    if words > HEADLINE_MAX_WORDS or len(_sentences(text)) > 1:
        return f"not a headline: {words} words, {len(_sentences(text))} sentences"
    for fn in (check_numbers, check_dates, check_quotes, check_lifted_quote,
               check_duration_noun):
        why = fn(text, ev)
        if why:
            return why
    return None


def check_quotes(sent: str, ev: Evidence) -> str | None:
    found = std.e14_quotes_are_verbatim("", sent, ev.index)
    return f"quotation not verbatim in this story's text ({found[0].message[:80]})" \
        if found else None


_SPEECH = re.compile(
    r"\b(?:said|says|told|warned|vowed|declared|stated|added|insisted|"
    r"claimed|argued|announced|promised|threatened)\b", re.I)


def check_lifted_quote(sent: str, ev: Evidence) -> str | None:
    """Reported speech that lifts a quotation must not end somewhere it never went.

    When a sentence reporting speech shares a run of three or more consecutive
    words with a quotation in the story's text, every content word after that
    run must be in the quotation's own sentence. "Those who clung to the woke
    department would be purged" lifts "clung to the woke department" from a
    quotation that ends "no longer work here", and "purged" is not in it.
    """
    if not _SPEECH.search(sent) or not ev.quotes:
        return None
    words = _fold_words(sent)
    for q in ev.quotes:
        if len(q) < 3:
            continue
        qset = {" ".join(q[i:i + 3]) for i in range(len(q) - 2)}
        run_end, run = None, ""
        for i in range(len(words) - 2):
            if " ".join(words[i:i + 3]) in qset:
                run_end, run = i + 3, " ".join(words[i:i + 3])
        if run_end is None:
            continue
        rest = " ".join(words[run_end:])
        # Every sentence of the story that carries the lifted words is a
        # legitimate home for what follows them.
        homes = [s for s in ev.sentences
                 if run in " ".join(_fold_words(s))] or [" ".join(q)]
        allowed: set[str] = set()
        for home in homes:
            allowed |= std.title_word_stems(home)
        stray = sorted(std.title_word_stems(rest) - allowed)
        if stray:
            return (f"reported speech lifts a quotation and ends on words it "
                    f"never said ({', '.join(stray[:3])})")
    return None


def check_hedge(sent: str) -> str | None:
    found = std.e15_hedge_is_not_attribution(sent)
    return "a hedge stands in for attribution (E-15)" if found else None


def check_quote_closed(sent: str, ev: Evidence | None = None) -> str | None:
    """A quotation that never closes makes whatever follows it the speaker's.
    The 2026-10-17 TL;DR shipped `saying, "No, I don't see that. The Iran war
    began on February 28 with US-Israeli strikes.`, so Void's own background
    line read as Trump's words. `_sentences` keeps an open quotation joined to
    what follows it, so the cut takes the whole unclosed span (S-04)."""
    return "a quotation that never closes (S-04)" if _open_quote(sent) else None


# ---------------------------------------------------------------------------
# The card gate (2026-11-20). The export's cut-and-publish step
# (cut_confirmed.py) removes a card sentence its index CONFIRMS as wrong, but
# it runs after the TL;DR and the On Air script were written from the uncut
# cards, so on 2026-11-19 a sentence cut from a card ("the 2020 Brexit
# settlement") was printed in the TL;DR and spoken on air. The brief sets the
# same verdict here, one gate per story, before it grounds anything; every
# Evidence built for that story carries it, and a sentence grounded against
# the whole day (a title line, a desk item, a moved TL;DR sentence) is asked
# of the story it names most distinctly (map_sentence).
# ---------------------------------------------------------------------------
_CARD_GATES: dict = {}
_GATE_EVS: list = []


def set_card_gates(gates: dict, clusters: Iterable[dict[str, Any]] = ()) -> None:
    """Register {cluster id: sentence -> reason or None} for this process."""
    global _GATE_EVS
    _CARD_GATES.clear()
    _CARD_GATES.update(gates or {})
    # Every story, gated or not: a whole-day sentence is routed to the story
    # it names, and takes that story's gate or none. Routing over the gated
    # stories only sent the 2026-11-19 ICJ sentence ("2017 military
    # operations", in 16 of its sources) to another story's index, which
    # "confirmed" 2017 absent: a true fact cut by a borrowed verdict.
    _GATE_EVS = [Evidence(c) for c in clusters]


def clear_card_gates() -> None:
    global _GATE_EVS
    _CARD_GATES.clear()
    _GATE_EVS = []


_ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
          "seventeen", "eighteen", "nineteen"]
_TENS_W = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_TWO_DIGIT = (r"(?:" + "|".join(_TEENS) + r"|(?:" + "|".join(_TENS_W) + r")(?:[- ](?:"
              + "|".join(_ONES) + r"))?)")
_ONE_TO_99 = r"(?:" + _TWO_DIGIT + "|" + "|".join(_ONES) + r")"
_YEAR_2000 = re.compile(r"\btwo thousand(?: and)?(?: (" + _ONE_TO_99 + r"))?\b", re.I)
_YEAR_CENTURY = re.compile(r"\b(nineteen|twenty) (" + _TWO_DIGIT + r")\b", re.I)


def _small(words: str) -> int:
    w = words.lower().replace("-", " ").split()
    n = 0
    for t in w:
        if t in _ONES:
            n += _ONES.index(t) + 1
        elif t in _TEENS:
            n += _TEENS.index(t) + 10
        elif t in _TENS_W:
            n += (_TENS_W.index(t) + 2) * 10
    return n


def spoken_years(text: str) -> str:
    """Years a script spells out, as digits, for the card gate only.

    On Air writes "the two thousand twenty Brexit settlement", and E-13 reads
    digits. Only the year shapes are rewritten ("two thousand twenty" 2020,
    "twenty seventeen" 2017, "nineteen forty-eight" 1948): a general spoken
    number is not, because "twenty seventeen" read as a cardinal is 37, and a
    number no source carries would cut a true sentence.
    """
    text = _YEAR_2000.sub(lambda m: str(2000 + (_small(m.group(1)) if m.group(1) else 0)), text)
    return _YEAR_CENTURY.sub(
        lambda m: str((19 if m.group(1).lower() == "nineteen" else 20) * 100 + _small(m.group(2))),
        text)


def _gate_for(sent: str, ev: Evidence):
    """The gate of the story this sentence is judged against, or None.

    Evidence for one story answers with that story's gate alone: a story
    whose index cannot confirm an absence has none, and borrows none.
    """
    if ev.cid:
        return ev.gate
    if not _GATE_EVS:
        return None
    ranked = map_sentence(sent, _GATE_EVS)
    return _GATE_EVS[ranked[0]].gate if ranked else None


# Void's own lines are not story claims (A6, 2026-12-25; 12-20 plan A8). The
# script's date line ("Today is Sunday, December 20.") is written from the
# edition's date, not from a story, and the bare transition ("To Bangladesh.",
# "To the Red Sea region.", "To Gaza now.") names a place the next story
# carries. Both were cut daily, 12-20 to 12-24, as a date or a name no story
# carries. Only these exact shapes are exempt: a "To" line that goes on to say
# something ("To Washington, where ...") is a claim and is judged, with the
# preposition read as no part of the name.
_DATE_LINE = re.compile(
    r"^Today is (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
    r"(?:,\s+(?:" + "|".join(m.capitalize() for m in (
        "january february march april may june july august september october "
        "november december").split()) + r")\s+\d{1,2}(?:,\s+\d{4})?)?\.$")
_TO_PLACE = re.compile(
    r"^(?:And\s+)?(?:Now\s+)?to\s+(?:the\s+)?[A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){0,3}"
    r"(?:\s+(?:region|border|coast|capital))?(?:,?\s+now)?\.$", re.I)


def is_house_line(sent: str) -> bool:
    """The script's date line or a bare "To <Place>." transition."""
    s = (sent or "").strip()
    if _DATE_LINE.match(s):
        return True
    m = _TO_PLACE.match(s)
    return bool(m) and s.split()[0][:1].isupper()


def sentence_problem(sent: str, ev: Evidence, prev: str | None = None) -> str | None:
    """The first reason this sentence cannot ship against this story, or None."""
    if is_house_line(sent):
        return None
    if check_quote_closed(sent):
        return check_quote_closed(sent)
    for fn in (check_numbers, check_names, check_dates, check_quotes,
               check_lifted_quote, check_predicate):
        why = fn(sent, ev)
        if why:
            return why
    gate = _gate_for(sent, ev)
    if gate:
        why = gate(spoken_years(sent))
        if why:
            return why
    return check_total(sent, prev) or check_hedge(sent)


# ---------------------------------------------------------------------------
# Paragraphs and products
# ---------------------------------------------------------------------------
def _open_quote(text: str) -> bool:
    return (text.count("\u201c") > text.count("\u201d")) or text.count('"') % 2 == 1


def _sentences(text: str) -> list[str]:
    """Sentences, never split inside an open quotation: a quotation that spans a
    full stop is one claim and is judged whole."""
    out: list[str] = []
    for piece in G.sentences_of(text):
        if out and _open_quote(out[-1]):
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return out


def ground_text(text: str, cluster: dict[str, Any] | str | Evidence, *,
                product: str = "text",
                formulas: Iterable[str] = ()) -> tuple[str, list[Cut]]:
    """`text` with every sentence that fails against ONE story cut.

    Paragraph breaks are kept; a paragraph emptied by the cut is dropped.
    A sentence that opens with one of `formulas` (the programme's own fixed
    lines, "One more before Void Opinion.") is the house speaking, not the
    story, and is kept.
    """
    formulas = tuple(f for f in formulas if f)
    if not text:
        return text, []
    ev = cluster if isinstance(cluster, Evidence) else Evidence(cluster)
    cuts: list[Cut] = []
    paras = []
    for para in re.split(r"\n\s*\n", text):
        kept: list[str] = []
        prev = None
        for line in para.split("\n"):
            for sent in _sentences(line):
                if formulas and sent.startswith(formulas):
                    kept.append(sent)
                    prev = sent
                    continue
                why = sentence_problem(sent, ev, prev)
                if why:
                    cuts.append(Cut(product, sent, why))
                else:
                    kept.append(sent)
                prev = sent
        if kept:
            paras.append(" ".join(kept))
    return "\n\n".join(paras), cuts


# --- one story per paragraph ------------------------------------------------
_CAP_TOKEN = re.compile(r"\b[A-Z][A-Za-z'’&-]+")
_GENERIC_CAPS = frozenset("""
the a an in on at it he she they this that these those but and for with as
mr mrs ms dr president prime minister secretary general chief officials
official government department court police state states national federal
monday tuesday wednesday thursday friday saturday sunday january february
march april may june july august september october november december
""".split())


def _entities(text: str) -> set[str]:
    """Capitalised words that are not a sentence's first word, folded."""
    out: set[str] = set()
    for line in (text or "").split("\n"):
        for sent in G.sentences_of(line):
            for i, m in enumerate(_CAP_TOKEN.finditer(_collapse_spelled(sent))):
                if m.start() == 0 or (i == 0 and not sent[:m.start()].strip(" \"'“")):
                    continue
                w = re.sub(r"['’]s$", "", m.group(0)).lower()
                if len(w) >= 3 and w not in _GENERIC_CAPS:
                    out.add(w)
            out.update(G.proper_names(sent))
    return out


def map_sentence(sent: str, evs: list[Evidence]) -> list[int]:
    """Clusters whose DISTINCT entities this sentence names, best first."""
    ents = _entities(sent)
    if not ents:
        return []
    scores = []
    for i, ev in enumerate(evs):
        others: set[str] = set()
        for j, o in enumerate(evs):
            if j != i:
                others |= o.entities
        distinct = (ev.entities - others) & ents
        if distinct:
            scores.append((len(distinct), i))
    return [i for _, i in sorted(scores, key=lambda x: (-x[0], x[1]))]


def ground_brief(text: str, clusters: list[dict[str, Any]],
                 product: str = "tldr") -> tuple[str, list[Cut]]:
    """The TL;DR: each paragraph mapped to its story, one story per paragraph,
    each paragraph grounded against that story alone."""
    if not text or not clusters:
        return text, []
    evs = [Evidence(c) for c in clusters]
    union = Evidence("\n".join(e.text for e in evs))
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    sents_by_para = [[s for line in p.split("\n") for s in _sentences(line)]
                     for p in paras]
    # The paragraph's story: the cluster its sentences name most distinctly.
    owner: list[int | None] = []
    for sents in sents_by_para:
        votes: dict[int, int] = {}
        for k, s in enumerate(sents):
            ranked = map_sentence(s, evs)
            if ranked:
                votes[ranked[0]] = votes.get(ranked[0], 0) + (3 if k == 0 else 1)
        owner.append(max(votes, key=lambda i: (votes[i], -i)) if votes else None)
    owned = {o for o in owner if o is not None}

    cuts: list[Cut] = []
    out_paras: list[str] = []
    for sents, own in zip(sents_by_para, owner):
        keep: list[str] = []
        moved: dict[int, list[str]] = {}
        for s in sents:
            ranked = map_sentence(s, evs)
            if own is not None and ranked and own not in ranked:
                other = ranked[0]
                if other in owned:
                    cuts.append(Cut(product, s, "names another story that has its "
                                                "own paragraph (one story per paragraph)"))
                else:
                    moved.setdefault(other, []).append(s)
                continue
            keep.append(s)
        for para_sents, idx in [(keep, own)] + [(v, k) for k, v in moved.items()]:
            if not para_sents:
                continue
            ev = evs[idx] if idx is not None else union
            kept, more = ground_text(" ".join(para_sents), ev, product=product)
            cuts.extend(more)
            if kept:
                out_paras.append(kept)
            if idx is not None:
                owned.add(idx)
    return "\n\n".join(out_paras), cuts


def log_cuts(cuts: Iterable[Cut], prefix: str = "  [grounding]") -> None:
    for c in cuts:
        print(f"{prefix} {c}")


# ---------------------------------------------------------------------------
# The card itself, at write time (Stage 2, 8d.3)
# ---------------------------------------------------------------------------
_REPAIRABLE = ("E-13", "E-14", "E-16")


def repair_card(summary: str, sources=None, *, title: str = "",
                removed_text: str | None = None,
                kept_text: str | None = None) -> tuple[str, list[Cut]]:
    """A card summary with every sentence E-13, E-14 or E-16 fails CUT.

    A sentence goes when it opens by changing the subject ("Separately,"),
    with the sentences after it until one names something the card named
    before the shift. With `sources` (the text the card was WRITTEN from, or a
    grounding index), a sentence also goes when it states a number no source
    carries or one the sources attach to another name, or quotes words no
    source says (or punctuates). Pass `sources` only when it is complete: a
    card cached from an earlier run was written from bodies step 10 has since
    cut, and an absence there means "cannot confirm", never "invented". With
    `removed_text` (the members a coherence pass removed) and `kept_text`, a
    sentence whose names appear in the removed members and in none of the
    kept ones goes too: the Kanye West paragraph on the Putin card. That is
    positive evidence of where the sentence came from, so it holds however
    much of the kept bodies survives.

    Deterministic, so a failing card costs no model call: regeneration is the
    fallback for what a cut cannot fix (a headline), never the first resort.
    """
    if not summary:
        return summary, []
    ev = std._evidence(sources) if sources else None
    decimals = getattr(ev, "decimals", True)
    removed = _norm_names(removed_text) if removed_text else None
    kept_folded = _norm_names(kept_text) if kept_text else ""
    seen: list[str] = list(G.proper_names(title or ""))
    before = _entities(title or "")
    shifted = False
    kept: list[str] = []
    cuts: list[Cut] = []
    for sent in _sentences(summary):
        # Two measures joined as one that do not convert: the second figure
        # is cut, the sentence kept (A1, 2026-12-25, the FP-7 "250km, or up
        # to 186 miles"). Subtraction only; nothing is written in its place.
        for _span, second in std.unit_conversion_problems(sent):
            frag = second
            if frag.lstrip().startswith("("):
                close = sent.find(")", sent.find(frag) + len(frag))
                if close >= 0:
                    frag = sent[sent.find(frag):close + 1]
            if frag in sent:
                at = sent.find(frag) + len(frag)
                if frag.lstrip().startswith(",") and sent[at:at + 1] == ",":
                    frag += ","  # the clause's closing comma goes with it
                sent = re.sub(r"\s+([,.;:])", r"\1", sent.replace(frag, "", 1))
                cuts.append(Cut("card", frag.strip(), "E-13 two measures that do not convert"))
        names = list(G.proper_names(sent))
        for m in std._DEFINITE.finditer(sent):
            for nm in reversed(seen):
                if nm.split(" ")[0] == m.group(1) and nm not in names:
                    names.append(nm)
                    break
        why = None
        if std.TOPIC_SHIFT_RE.match(sent):
            why, shifted = "E-16 opens on another story", True
        elif shifted:
            if _entities(sent) & before:
                shifted = False
            else:
                why = "E-16 continues the other story"
        if not why and ev is not None:
            for n in sorted(std._checkable_numbers(sent, ev)):
                if not ev.has_number(n):
                    if "." in n and not decimals:
                        continue
                    why = f"E-13 {n} is in no source"
                    break
                rival = std._misattached(ev, n, names, sent)
                if rival:
                    why = f"E-13 {n} is attached to {rival!r} in no source"
                    break
        if not why and ev is not None:
            found = std.e14_quotes_are_verbatim("", sent, ev)
            if found:
                why = "E-14 " + found[0].message[:80]
        if not why and removed:
            multi = [" ".join(_norm_names(n).split()[-2:]) for n in G.proper_names(sent)
                     if not all(t in _TITLE_WORDS for t in n.split())]
            # A name counts on its last two words ("NATO Secretary General
            # Mark Rutte" for "Mark Rutte").
            if multi and any(m in removed for m in multi) \
                    and not any(m in kept_folded for m in multi):
                why = "names only members the coherence pass removed"
        if why:
            cuts.append(Cut("card", sent, why))
        else:
            kept.append(sent)
            if not shifted:
                before |= _entities(sent)
        seen.extend(G.proper_names(sent))
    return " ".join(kept), cuts


# ---------------------------------------------------------------------------
# After the cut: the kill list, then the lede (Stage 2 8d.3 and the export's
# cut-and-publish)
# ---------------------------------------------------------------------------
# A cut subtracts and never re-read what it left. On 2026-12-16 four of the
# twenty opened on a sentence that pointed back at the one the cut removed
# ("The incident follows statements from ...", under an Iran tanker strike),
# and On Air read them aloud. And the kill list was enforced on the Weekly and
# never on a card: "navigating" printed on four consecutive days, and "The
# exchange underscores strained relations" put a significance claim in Void's
# voice. Both repairs are subtractions or a move of an already-checked point,
# never new prose.
try:
    from utils.prohibited_terms import find_prohibited as _find_prohibited
except ImportError:  # pragma: no cover - repo root on the path
    from pipeline.utils.prohibited_terms import find_prohibited as _find_prohibited  # type: ignore

LEDE_POINT_MIN_STEMS = 2
# A point written about the coverage ("All sources report that ...", "Sources
# confirm ...") is a statement about the outlets, not a lede; it is not moved.
_COVERAGE_META = re.compile(
    r"^\W*(?:(?:all|most|many|several|some|both|multiple|the)\s+)?"
    r"(?:sources|outlets|reports|coverage|accounts)\b", re.I)


# Measured over the 620 cards printed in the twenty, 2026-11-16..12-16, before
# this rule existed: the bare finder hit 11 sentences, and 7 were the navigate
# family used literally ("Three oil tankers struck naval mines while
# attempting to navigate out of the Strait of Hormuz", "rescue teams
# navigating icy roads", "navigating software"). Cutting those removes the
# story's own facts. So "navigate" counts only with an abstract object (the
# slop is "navigating challenges", not "navigating the strait"), and a
# sentence in reported speech is the speaker's wording, paraphrased.
_NAVIGATE = re.compile(r"^navigat", re.I)
_NAVIGATE_ABSTRACT = re.compile(
    r"\bnavigat\w*\s+(?:[\w'\u2019,-]+\s+){0,4}?"
    r"(?:challenges?|complexit\w*|uncertaint\w*|tensions?|pressures?|difficult\w*|"
    r"landscape|obstacles?|hurdles?|turbulen\w*|crisis|crises|dilemmas?|politics|"
    r"relationships?|headwinds|trade-offs?|tradeoffs?|realities|issues)\b", re.I)
# "pave(s) the way" is not cut from a card: it usually carries a stated
# purpose ("easing export controls on Syria to pave the way for greater
# American investment", 2026-12), so the cut would lose a sourced fact over a
# phrasing. It stays on the kill list for Void's own prose elsewhere.
_PAVE = re.compile(r"\bpav(?:e|es|ed|ing)\s+the\s+way\b", re.I)
_REPORTED = re.compile(
    r"\b(?:said|says|say|stated|states|told|tells|according to|announced|argued|argues|"
    r"noted|noting|warned|warns|praised|called|calls|described|described|claimed|claims|"
    r"added|insisted|wrote)\b")


def kill_list_hits(sent: str) -> list[str]:
    """Kill-list terms (significance and AI slop) in Void's own voice.

    `prohibited_terms.find_prohibited`, never the wider PROHIBITED_TERMS,
    which holds words sources legitimately use ("crackdown", "historic").
    Not counted: a term inside a quotation (the speaker's word, and a
    quotation is kept whole), any term in a sentence of reported speech
    ("Lapid stated that the development paved the way ..."), and the
    navigate family unless its object is abstract (see above).
    """
    outside = " ".join(std.outside_quote_spans(sent or ""))
    if _REPORTED.search(outside):
        return []
    return [h for h in _find_prohibited(outside)
            if (not _NAVIGATE.match(h) or _NAVIGATE_ABSTRACT.search(outside))
            and not _PAVE.search(h)]


def _drop_sentence(text: str, sent: str) -> str:
    """`text` without `sent` and the spaces after it; paragraph breaks kept."""
    i = (text or "").find(sent)
    if i < 0:
        return text
    j = i + len(sent)
    while j < len(text) and text[j] == " ":
        j += 1
    out = text[:i] + text[j:]
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def cut_kill_list(summary: str, product: str = "card") -> tuple[str, list[Cut]]:
    """`summary` with every sentence carrying a kill-list term outside quotes
    cut. Never empties the summary: when every sentence would go, nothing is
    cut and the finding is left for the gates that read it."""
    if not summary:
        return summary, []
    out = summary
    cuts: list[Cut] = []
    for sent in std.sentences(summary):
        hits = kill_list_hits(sent)
        if hits:
            out = _drop_sentence(out, sent)
            cuts.append(Cut(product, sent, f"kill list: {', '.join(hits)}"))
    if not out.strip():
        return summary, []
    return out, cuts


def _point_list(value) -> list:
    """A points field as a list; a JSON string (as a state row holds it) is
    decoded, never read as one point."""
    if isinstance(value, str) and value.lstrip().startswith("["):
        try:
            import json
            decoded = json.loads(value)
            if isinstance(decoded, list):
                return decoded
        except ValueError:
            return []
    return std.as_points(value)


def repair_lede(title: str, summary: str, consensus_points=None) -> tuple[str, str | None]:
    """E-20's repair: (summary, the lede prepended or None).

    When sentence 1 points back at nothing (`standard.orphan_lede`) and
    consensus point 1 shares at least two headline stems, that point is
    prepended as the lede. Otherwise nothing changes: no point, a point that
    does not name the headline's subject, a point that is itself an orphan or
    carries a kill-list term, or one the summary already holds.

    The point is not new prose. It was written with the card and read by
    E-13, E-14 and E-16 against the same evidence before this runs, and every
    caller re-validates the card afterwards and keeps the old summary if the
    lede adds an enforced finding.
    """
    if not summary or not std.orphan_lede(title, summary):
        return summary, None
    points = _point_list(consensus_points)
    if not points:
        return summary, None
    lede = re.sub(r"\s+", " ", std.point_text(points[0])).strip()
    if not lede or lede in summary:
        return summary, None
    if len(std.title_word_stems(lede) & std.title_word_stems(title)) < LEDE_POINT_MIN_STEMS:
        return summary, None
    if std.orphan_lede(title, lede) or kill_list_hits(lede) or _COVERAGE_META.match(lede):
        return summary, None
    if not lede.endswith(std._TERMINAL):
        lede += "."
    return f"{lede} {summary.lstrip()}", lede


# A bare referent (A1, 2026-12-25). The HBO card opened "The company carries
# $87 billion in debt": the one source of the figure gives it to Skydance, and
# with the sentence that named Skydance gone, "The company" read as HBO. E-20
# found the lede and could not repair it (consensus point 1 is a coverage
# line). When sentence 1 opens on one of these nouns, E-20 fires and the
# repair changes nothing, sentence 1 is cut; nothing is written in its place.
_BARE_REFERENT = re.compile(
    r"^\W*The\s+(?:company|firm|group|agency|organization|organisation)\b")


def bare_referent_lede(title: str, summary: str) -> str | None:
    """Sentence 1, when it opens on a bare referent that E-20 says points back
    at nothing; None otherwise."""
    sents = std.sentences(summary or "")
    if not sents or not _BARE_REFERENT.match(sents[0]):
        return None
    return sents[0] if std.orphan_lede(title, summary) else None


def after_cut(title: str, summary: str, consensus_points=None, *,
              cut: bool = False) -> tuple[str, list[Cut], str | None]:
    """The post-condition every cut path runs: the kill list, then the lede.

    The kill list is cut on every card. The lede is repaired only after a cut
    (a grounded one, `cut`, or a kill-list one here): a lede the writer
    composed is the critique pass's to judge (L-01), and E-20 is advisory.
    Returns (summary, kill-list cuts, the lede prepended or None).
    """
    new, kcuts = cut_kill_list(summary)
    lede = None
    bare = bare_referent_lede(title, new)
    if cut or kcuts or bare:
        new, lede = repair_lede(title, new, consensus_points)
    if bare and not lede and len(std.sentences(new)) > 1:
        new = _drop_sentence(new, bare)
        kcuts = kcuts + [Cut("card", bare, "E-20 bare referent lede, no repair")]
    return new, kcuts, lede
