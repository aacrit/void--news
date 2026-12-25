"""A verification index for the sources a card was written from. NOT their text.

E-13 and E-14 read a card against its sources. Both can only run where those
sources still exist, and `articles.full_text` lives in `pipeline_state.db`,
which is gitignored and dies with the Actions cache, while
`deepdive/<id>.json` keeps only each source's RSS snippet. That gap is why the
2026-09-20 feed audit could not resolve two of its findings either way: no
audit can confirm or refute a claim against evidence nobody kept.

WHY THIS MODULE NO LONGER STORES PROSE (2026-09-22). It used to write up to
24,000 characters of each source article into `frontend/build-data/grounding/`,
which the repo commits, and the repo keeps every commit forever. Measured on
the committed tree: 35 files, 975 records, **519,041 characters of publisher
article text**, longest single record 10,003 characters, in a public
repository's permanent history.

`docs/IP-COMPLIANCE.md` names as its single highest-priority control: do not
store `full_text` permanently, truncate it or delete it, store the derived
scores and not the source text. The daily pipeline obeys that at
`main.py` step 10, truncating `full_text` to 300 characters after analysis. So
the throwaway database was protected and the permanent public repo leaked. The
protection was pointing the wrong way.

Deleting the module was not an option: E-13 and E-14 are how Rule 1 is
enforced against fabricated numbers and invented quotations, and an audit with
no evidence is not an audit.

WHAT IS STORED INSTEAD, and why each part is sufficient:

  numbers   E-13 asks "does this multi-digit number appear in any source?".
            That needs the SET of numbers, nothing more. A list of integers is
            not expressive content and cannot be read as journalism.

  shingles  E-14 asks "does this span of four or more words appear verbatim?".
            That needs a membership test over word sequences, not the
            sequences themselves. So the record carries a Bloom filter of the
            source's overlapping 4-word shingles, folded the same way E-14
            folds a quotation. A Bloom filter answers membership and **cannot
            be inverted to recover text**: it is a bit array, the words are
            gone.

The trade is a false-positive rate, and its direction matters. A Bloom filter
never reports absent-when-present, so E-14 can never gain a false accusation
from this. It can report present-when-absent, which would let a fabricated
quotation through. That is the dangerous direction, so the rate is set low
(BLOOM_FP) and a quotation is only cleared when EVERY one of its consecutive
shingles is present: for a quote of k shingles the error compounds to
BLOOM_FP ** k, so a ten-word quote is cleared in error at about 1e-12. A
four-word quote, the shortest E-14 inspects, has one shingle and carries the
bare BLOOM_FP.

The cap stays, and stays recorded. A cap that went unrecorded would be worse
than no cap: an auditor would read a number's absence as fabrication when it
was merely cut off. Every record carries `truncated`, and a reader that sees it
set must not conclude "ungrounded" from this file alone. That is the same
defect the Weekly shipped by publishing `.limit(500)` as an exact count.

FORMAT 3 (2026-10-02, rev 85), three additions, each an index and never prose:

  decimals  "8.3%" used to read as the single digits 8 and 3, both ignored,
            so a decimal figure was never checked at all (audit 3 item 3).
            Numbers now keep their decimal part: 8.3, 47.6, 1.79.

  contexts  E-13 asked only whether a number exists somewhere. The Iraq card of
            2026-10-01 attached 4,419 U.S. deaths to Operation Inherent Resolve;
            the sources attach it to the 23 years since 2003, and E-13 passed
            because 4,419 is in them. A second Bloom filter holds (number, word)
            pairs from each SOURCE SENTENCE that carries a number, so a check
            can ask "does any source sentence put this number beside this word
            or this name?". Pairs, hashed into bits: no sentence can be read
            back.

  junctions E-14's shingles strip punctuation, so a quotation whose ellipsis
            was turned into a full stop read as verbatim (the Hegseth card,
            2026-10-01). A third Bloom filter holds every PUNCTUATED word
            junction ("department...no"), so a quotation that changes the
            punctuation between two words fails. An ellipsis in the card is the
            one legitimate cut mark and is honoured.

WHEN THE INDEX IS BUILT (rev 85). Step 10 of `main.py` truncates every body to
300 characters, and `export_static.py` used to build this record afterwards,
so the median indexed article was 496 characters and a post-run audit
false-flagged 48 numbers and 6 quotations across one top 20. Stage 2 now
writes the record at 8f from the bodies it reviewed (`stage2.write_bench_index`),
before step 10, and the export keeps that record rather than rebuilding it
from the stubs. Each article row says whether its body was already a
300-character stub when indexed (`stub`), because an article carried in from
an earlier run by the 36-hour lookback was truncated by THAT run's step 10,
and coverage has to be judged honestly.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import pathlib
import re
from typing import Any

# How much of each article is INDEXED. No text is stored, so this is a bound
# on work and on index size rather than on retained content.
#
# 24,000 until rev 85, when it was never reached: the index was built after
# step 10 had cut every body to 300 characters. Built from whole bodies, 24,000
# would commit roughly 300 KB per cluster, 10 MB a day, into a repository that
# keeps every commit.
#
# PER PASSAGE since 2026-12-07. Until then this was ONE budget shared by the
# title, the RSS summary and the body, in that order, so a long title plus
# summary ate into the body: on 2026-12-06 seven of thirty shipped cards had a
# row whose body was indexed short of the 2,200 characters the writer read
# (Business Recorder's 1,062 characters of title and summary left 1,938 of
# body), and every E-13 and E-14 absence on those cards read "cannot confirm".
# Now each passage has its own bound. The body's is PER_ARTICLE_CHARS, above
# WRITER_BODY_CHARS, so the index always covers the excerpt the writer read;
# the title and the summary are indexed up to PASSAGE_CHARS each, because the
# writer reads the summary whole when an article has no body. Measured on the
# committed 2026-12-06 bench (45 records, 1,047 rows, 745 KB): +5.8% indexed
# characters, so about +22 KB of Bloom bits plus about +22 KB for the new
# `bodyIndexed` field, roughly +6% a day. Indexing whole bodies instead would
# be +47% of the index. Each row still
# records `truncated` for anything longer, `bodyIndexed` says how much of the
# body the index holds, and `summaryIndexed` (written only when a summary was
# cut) how much of the summary.
PER_ARTICLE_CHARS = 3_000

# The most of one body the card writer reads: `cluster_summarizer.
# _ARTICLE_BODY_MAX_CHARS`, a sentence-bounded excerpt of the stripped body.
# tests/test_grounding.py asserts the two agree and that PER_ARTICLE_CHARS is
# not below it.
WRITER_BODY_CHARS = 2_200

# Bound on a title or an RSS summary. A summary longer than this is recorded
# (`summaryIndexed` below `summaryChars`), and on an article with no body that
# row then cannot confirm an absence.
PASSAGE_CHARS = 3_000

DIRNAME = "grounding"

# Record format version, so an audit reading an old file knows it holds prose
# and a new one knows it holds an index. 2 is the first index; 3 adds decimals,
# number contexts and punctuated junctions. A format-2 record is still an index
# (no prose) and is still read, with the format-3 questions answered "unknown".
FORMAT = 3
MIN_INDEX_FORMAT = 2

# The step-10 stub: `main.py` cuts a body to 297 characters plus "...".
STUB_CHARS = 300

# Where an index was built. "pre-truncation" is Stage 2 at 8f, from the bodies
# the card was reviewed against; "export" is the fallback in export_static.py,
# from whatever the database still holds after step 10.
STAGE_PRE = "pre-truncation"
STAGE_EXPORT = "export"

# Context pairs are a SECONDARY check whose error direction is lenient (a false
# positive clears an attachment), so they take a looser rate than quotations.
CONTEXT_FP = 0.02

# Words either side of a number that count as its context. The whole sentence
# was measured first and made the context filter the largest part of the
# record; the words that say what a number counts sit beside it.
CONTEXT_WINDOW = 6

# Words per shingle. Four, because that is E-14's own floor for what counts as
# a quotation, so the shortest inspectable quote maps to exactly one shingle.
SHINGLE_WORDS = 4

# Target false-positive rate per shingle lookup. See the note above on why the
# direction of this error matters and why it compounds away on longer quotes.
BLOOM_FP = 0.001


# --------------------------------------------------------------------------
# A minimal Bloom filter. Pure stdlib, deterministic, and small enough that the
# index is smaller than the prose it replaces.
# --------------------------------------------------------------------------

def _bloom_params(n_items: int, fp: float = BLOOM_FP) -> tuple[int, int]:
    """(bits, hashes) for n items at the target false-positive rate."""
    n = max(1, n_items)
    bits = max(64, int(math.ceil(-(n * math.log(fp)) / (math.log(2) ** 2))))
    bits += (-bits) % 8  # whole bytes
    hashes = max(1, int(round((bits / n) * math.log(2))))
    return bits, min(hashes, 16)


def _bloom_positions(token: str, bits: int, hashes: int):
    """Deterministic hash positions for a token, derived from one digest."""
    digest = hashlib.sha256(token.encode("utf-8")).digest()
    for i in range(hashes):
        # 4 bytes per hash, cycling the digest for more than 8 hashes.
        off = (i * 4) % (len(digest) - 4)
        yield int.from_bytes(digest[off:off + 4], "big") % bits


class Bloom:
    """Membership only. There is no way back to the inserted tokens."""

    __slots__ = ("bits", "hashes", "array")

    def __init__(self, bits: int, hashes: int, array: bytearray | None = None):
        self.bits = bits
        self.hashes = hashes
        self.array = array if array is not None else bytearray(bits // 8)

    def add(self, token: str) -> None:
        for p in _bloom_positions(token, self.bits, self.hashes):
            self.array[p >> 3] |= 1 << (p & 7)

    def __contains__(self, token: str) -> bool:
        return all(self.array[p >> 3] & (1 << (p & 7))
                   for p in _bloom_positions(token, self.bits, self.hashes))

    def encode(self) -> str:
        return base64.b64encode(bytes(self.array)).decode("ascii")

    @classmethod
    def decode(cls, bits: int, hashes: int, blob: str) -> "Bloom":
        return cls(bits, hashes, bytearray(base64.b64decode(blob)))


# --------------------------------------------------------------------------
# Folding and extraction. These must stay in lock-step with standard.py's
# _fold_quote and _numbers, or the index answers a different question from the
# one E-13 and E-14 ask. tests/test_grounding.py asserts that they agree.
# --------------------------------------------------------------------------

# A number, with its thousands separators and its decimal part. "8.3%" is 8.3,
# "1,200" is 1200, "47.6 percent" is 47.6.
#
# A number glued to a unit is the number (CEO 2026-12-07, kdd-ws3-glued-units):
# "a 30km stretch" is 30 and "$40bn" is 40, exactly as "30 km" and "$40 bn"
# always were. Until then the closing \b refused any digit run followed by a
# letter, so a card writing "30km" was never checked and a source writing only
# "30km" could not confirm a card's "30". The units are an ALLOWLIST, not "any
# letters": "30th" and "2nd" (ordinals, which E-19 reads), "1990s" and "60s"
# (decades, read before as nothing and still nothing), "10am", and an
# identifier with a letter on both sides ("GFD-22T37", "A320") stay unread.
# The unit must end the word, so "22T37" is not "22 T". A superscript ("km²")
# is part of the unit. A glued read never starts on the decimal part of a
# number the plain read refused ("N1.84tn" is not 84).
_UNITS = (
    # money and magnitude: $40bn, $3.5m, 40mn, 12tn, 40k, $40B, 30pc, 25bps
    "bn|bln|b|mn|mln|m|tn|trn|k|pc|bps"
    # length, area, speed, mass: 30km, 100m, 15mm, 30cm, 12ft, 40mi, 30ha
    "|kms|km|cm|mm|ft|mi|mph|kph|kmh|ha|kg|mg|lbs|lb"
    # energy, power, data: 30GW, 40MW, 12kWh, 64GB
    "|kwh|mwh|gwh|twh|kw|mw|gw|tw|gb|tb"
)
# Read as written (A4, 2026-12-25). A clock time gives its hour only:
# "11:01 p.m." asked the sources for 1 and "6:42 p.m." for 42, and "6:00 a.m."
# for 0, so true times were cut as numbers in no source. The minutes after a
# colon are not read, on the card or in the sources. A digit run glued to a
# comma after a letter ("twenty,000", a writer's garble) is not read as 0.
_NOT_AFTER = r"(?<!\d:)(?<![A-Za-z],)"
_PLAIN_NUM = _NOT_AFTER + r"\b\d[\d,]*(?:\.\d+)?\b"
_GLUED_NUM = (_NOT_AFTER + r"(?<!\d[.,])\b\d[\d,]*(?:\.\d+)?"
              r"(?=(?i:" + _UNITS + r")[\u00b2\u00b3]?\b)")
_PLAIN_NUM_RE = re.compile(_PLAIN_NUM)
# Glued first: tried second, "3.5m" would be taken by the plain read as the
# lone digit 3, which is out of scope, and the 3.5 lost.
_NUM_RE = re.compile(_GLUED_NUM + "|" + _PLAIN_NUM)


def fold(text: str) -> str:
    """Lowercase, straighten the punctuation a summarizer rewrites, collapse.

    Mirrors `standard._fold_quote`. Kept here rather than imported because this
    module is loaded by the export and must not pull in the validator graph.
    """
    t = (text or "").lower()
    for curly, plain in (("‘", "'"), ("’", "'"), ("“", '"'),
                         ("”", '"'), ("–", "-"), ("—", "-")):
        t = t.replace(curly, plain)
    return re.sub(r"\s+", " ", t).strip()


def norm_number(raw: str) -> str | None:
    """One number token normalised, or None when it is out of scope.

    Integers need two digits or more, so "five officers" and a lone digit are
    out. A decimal is always in scope: "8.3%" is a precise claim however short.
    Trailing zeros after the point are dropped, so 8.30 and 8.3 agree.
    """
    raw = (raw or "").replace(",", "")
    if "." in raw:
        whole, _, frac = raw.partition(".")
        frac = frac.rstrip("0")
        whole = whole.lstrip("0") or "0"
        if not whole.isdigit() or (frac and not frac.isdigit()):
            return None
        if frac:
            return f"{whole}.{frac}"
        raw = whole
    if raw.isdigit() and len(raw) >= 2:
        return raw.lstrip("0") or "0"
    return None


def _digit_numbers(text: str) -> set[str]:
    out = set()
    for m in _NUM_RE.finditer(text or ""):
        n = norm_number(m.group(0))
        if n is not None:
            out.add(n)
    return out


# A day written as an ordinal is the day (A4, 2026-12-25). A source that wrote
# "the 11th of November" carried no 11, so the Kenya card's "November 11" was
# cut as a number in no source. Only beside a month: "11th" alone is an
# ordinal, which E-19 reads, and "19th-century" is no date.
_MONTHS = (r"(?:January|February|March|April|May|June|July|August|September|"
           r"October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)")
_DAY_ORDINAL_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)\s+(?:of\s+)?" + _MONTHS + r"\b"
    r"|\b" + _MONTHS + r"\.?\s+(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)\b", re.I)


def day_ordinals_in(text: str) -> set[str]:
    """Days of the month written as ordinals beside a month, in scope (10-31)."""
    out = set()
    for m in _DAY_ORDINAL_RE.finditer(text or ""):
        n = norm_number(m.group(1) or m.group(2))
        if n is not None and 10 <= int(n) <= 31:
            out.add(n)
    return out


# Numbers spelled out, ten or more (A4, 2026-12-25; 12-20 plan A3).
# "forty-three injured officers" was never read, so a spelled figure on a
# card was never checked. Read on both sides, so a source that spells a
# number confirms a card that spells it or writes it in digits. Scope, to
# read nothing twice and nothing wrong:
#   - under ten is out, as a lone digit is ("three people died");
#   - a year shape is out ("twenty seventeen" is 2017, not 37; "nineteen
#     forty-eight"): a tens or teen word followed by a tens or teen word;
#   - before million, billion or trillion the MANTISSA is the number, as
#     "$15 million" is read as 15: "fifteen million" is 15, "seven billion
#     eight hundred million" is 7.8, and a single-digit mantissa ("seven
#     billion") is out, like "$7 billion";
#   - "twenty,000" (a garble of 20,000) is 20000;
#   - a run that ends in an ordinal word is out ("twenty-first").
_SP_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_SP_TENS = {w: 10 * (i + 2) for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SP_BIG = {"million": 10 ** 6, "billion": 10 ** 9, "trillion": 10 ** 12}
_SP_ORDINAL_TAIL = frozenset(
    "first second third fourth fifth sixth seventh eighth ninth".split())
_SP_TOKEN = re.compile(r"[A-Za-z]+|,000(?:,000)*\b|\S")


def _spelled_runs(text: str):
    """(value, scale) for each spelled cardinal run; with a big scale
    (million and up) the value is the mantissa in that scale."""
    toks = [t.lower() for t in _SP_TOKEN.findall((text or "").replace("-", " "))]
    i = 0
    while i < len(toks):
        if toks[i] not in _SP_UNITS and toks[i] not in _SP_TENS:
            i += 1
            continue
        start = i
        total = current = 0
        big = 0
        big_total = 0.0
        prev = None
        year = False
        while i < len(toks):
            w = toks[i]
            kind = ("teen" if w in _SP_UNITS and _SP_UNITS[w] >= 10 else
                    "unit" if w in _SP_UNITS else "tens" if w in _SP_TENS else None)
            if kind:
                if prev in ("teen", "tens") and kind in ("teen", "tens"):
                    year = True
                if prev == "unit" or (prev == "teen" and kind == "unit"):
                    break
                current += _SP_UNITS.get(w, _SP_TENS.get(w, 0))
                prev = kind
            elif w == "hundred" and prev in ("unit", "teen", "tens"):
                current = (current or 1) * 100
                prev = "scale"
            elif w == "thousand" and prev:
                total += (current or 1) * 1000
                current = 0
                prev = "scale"
            elif w in _SP_BIG and prev:
                part = total + current
                if not big:
                    big, big_total = _SP_BIG[w], float(part)
                else:
                    big_total += part * _SP_BIG[w] / big
                total = current = 0
                prev = "scale"
            elif (w == "and" and prev == "scale" and i + 1 < len(toks)
                  and (toks[i + 1] in _SP_UNITS or toks[i + 1] in _SP_TENS)):
                prev = "and"
            elif w.startswith(",000") and prev in ("unit", "teen", "tens"):
                current *= 1000 ** w.count(",000")
                i += 1
                break
            else:
                break
            i += 1
        # "the twenty-first century" is an ordinal, not twenty.
        if year or (i < len(toks) and toks[i] in _SP_ORDINAL_TAIL):
            continue
        if big:
            yield big_total + (total + current) / big, big
        else:
            yield float(total + current), 1


def spelled_numbers_in(text: str) -> set[str]:
    """Spelled cardinals of ten or more (see above), as `norm_number` strings."""
    out = set()
    for value, big in _spelled_runs(text):
        if value < 10 and (big == 1 or value == int(value)):
            continue
        raw = (str(int(value)) if value == int(value)
               else f"{value:.6f}".rstrip("0").rstrip("."))
        n = norm_number(raw)
        if n is not None:
            out.add(n)
    return out


def numbers_in(text: str) -> list[str]:
    """Numbers in scope, normalised. `standard._numbers` is this function."""
    out = _digit_numbers(text) | day_ordinals_in(text) | spelled_numbers_in(text)
    return sorted(out, key=lambda s: (len(s), s))


def written_numbers_in(text: str) -> set[str]:
    """Numbers in scope that `text` writes ONLY as words or as a day ordinal.

    A record built before 2026-12-25 never read these in its sources (its
    `spelled` flag is absent), so against such a record a card's spelled-only
    number cannot be confirmed absent and is not asked.
    """
    return set(numbers_in(text)) - _digit_numbers(text)


def glued_numbers_in(text: str) -> set[str]:
    """Numbers in scope that `text` writes ONLY glued to a unit ("30km").

    A record built before 2026-12-07 never indexed these (its `units` flag is
    absent), so against such a record a card's glued-only number is "cannot
    confirm", never "absent": the source may have written "30km" too.
    """
    plain = {n for m in _PLAIN_NUM_RE.finditer(text or "")
             if (n := norm_number(m.group(0))) is not None}
    return _digit_numbers(text) - plain


# Ordinals, second to tenth, in words or digits ("third", "3rd"). Recorded
# beside the numbers so E-19 can ask whether the sources carry the ordinal a
# card states ("Trump Hosts Third Meme Coin Gala", 2026-11-24: the summary
# never said third, and E-13 cannot see a word). "first" is out: "First Lady",
# "for the first time" and "first round" are prose far more often than counts.
# A record built before this key existed answers "unknown", never "absent".
_ORDINAL_WORDS = {"second": "2", "third": "3", "fourth": "4", "fifth": "5",
                  "sixth": "6", "seventh": "7", "eighth": "8", "ninth": "9",
                  "tenth": "10"}
_ORDINAL_RE = re.compile(
    r"\b(?:(" + "|".join(_ORDINAL_WORDS) + r")|([2-9]|10)(?:nd|rd|th))\b",
    re.IGNORECASE)


def ordinals_in(text: str) -> list[str]:
    """Ordinals second to tenth in `text`, as digit strings ("3" for third)."""
    out = set()
    for m in _ORDINAL_RE.finditer(text or ""):
        out.add(_ORDINAL_WORDS[m.group(1).lower()] if m.group(1) else m.group(2))
    return sorted(out, key=int)


# --------------------------------------------------------------------------
# Sentences, context words and proper names. Used at index time over the
# sources and at check time over the card, so both sides tokenise alike.
# --------------------------------------------------------------------------
# The closing quote or bracket stays with its sentence. It used to sit in the
# separator and was split away: `said, "No, I don't see that." The Iran war...`
# came back as `said, "No, I don't see that. The Iran war...`, so the 2026-10-17
# TL;DR put Void's own background line inside Trump's quotation.
_CLOSERS = r"\"'”’)\]"
_SENT_RE = re.compile(
    rf"(?:(?<=[.!?])|(?<=[.!?][{_CLOSERS}])|(?<=[.!?][{_CLOSERS}][{_CLOSERS}]))"
    r"\s+(?=[\"'“‘(\[]?[A-Z0-9])")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’&.-]*")
_CAP = r"[A-Z][\w'’&.-]*"
_LINK = r"(?:of|the|de|al|bin|von|van|la|du)"
_NAME_RE = re.compile(_CAP + r"(?:\s+" + _LINK + r"\s+" + _CAP + r"|\s+" + _CAP + r")+")
CONTEXT_STOP = frozenset("""
a an the and or but if of in on at to for from by with as into onto over under
about after before during since until than then that this these those there
their them they he she his her its it we our you your i me my is are was were
be been being has have had do does did will would could should may might can
not no nor so such per via also just only more most less least very said says
say told tell according while when where which who whom whose what why how
all any each both some other another many much few one two three four five six
seven eight nine ten percent per cent mr mrs ms dr last first new up out down
off against between among around
""".split())
NAME_OPENERS = frozenset("""
The A An In On But And This That These Those For As At By With When While If
Its His Her Their It He She They We After Before Since Until Over Under From
Into Across Such Both Each Many Most Some Every Yet Still So Then Now Here There
What Why How Where Who Which Meanwhile However Although Though Despite During
Against Within Without Among Between Following Last Next Separately Earlier
Later Also
""".split())


_ABBREV_END = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Gen|Sen|Rep|Gov|Lt|Col|Sgt|Capt|Cmdr|Adm|Jr|Sr|"
    r"Prof|Rev|Hon|No|Nos|vs|Inc|Corp|Co|Ltd|Jan|Feb|Mar|Apr|Aug|Sept?|Oct|Nov|"
    r"Dec)\.|\b(?:[A-Z]\.){1,3})$")


def sentences_of(text: str) -> list[str]:
    """Sentences, not split after "Mr." or an initial such as "U.S." or "J."."""
    out: list[str] = []
    for piece in _SENT_RE.split(text or ""):
        piece = piece.strip()
        if not piece:
            continue
        if out and _ABBREV_END.search(out[-1]):
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return out


def context_word(token: str) -> str | None:
    """A token as a context word: folded, possessive and plural light-stripped."""
    w = (token or "").replace("’", "'").lower().strip(".'-&")
    w = re.sub(r"'s$", "", w)
    if len(w) < 3 or w in CONTEXT_STOP or not w[0].isalpha():
        return None
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w


def context_words(sentence: str) -> set[str]:
    return {w for w in (context_word(t) for t in _WORD_RE.findall(sentence or ""))
            if w}


def name_key(name: str) -> str:
    t = (name or "").replace("’", "'").lower()
    t = re.sub(r"'s\b", "", t)
    return re.sub(r"\s+", " ", t.replace(".", "")).strip()


def proper_names(sentence: str) -> list[str]:
    """Multi-word capitalised names in a sentence, folded, openers removed."""
    out = []
    for m in _NAME_RE.finditer(sentence or ""):
        toks = m.group(0).split()
        while toks and (toks[0] in NAME_OPENERS or toks[0][:1].islower()):
            toks = toks[1:]
        while toks and toks[-1][:1].islower():
            toks = toks[:-1]
        if sum(1 for t in toks if t[:1].isupper()) < 2:
            continue
        out.append(name_key(" ".join(toks)))
    return out


def context_pairs(text: str):
    """(number, key) pairs from every sentence of `text` that carries a number.

    key is a context word within CONTEXT_WINDOW words of the number,
    "P:<name>" for a multi-word proper name anywhere in the same sentence, or "F:<first word>" for that name's first word, which is what lets
    a check see that the source puts the number beside a DIFFERENT
    "Operation ..." from the one the card names.
    """
    for sent in sentences_of(text):
        if not _NUM_RE.search(sent):
            continue
        names = set()
        for nm in proper_names(sent):
            names.add("P:" + nm)
            names.add("F:" + nm.split(" ")[0])
        toks = sent.split()
        for i, tok in enumerate(toks):
            for m in _NUM_RE.finditer(tok):
                n = norm_number(m.group(0))
                if n is None:
                    continue
                lo, hi = max(0, i - CONTEXT_WINDOW), i + CONTEXT_WINDOW + 1
                for w in context_words(" ".join(toks[lo:hi])):
                    yield n, w
                for k in names:
                    yield n, k


# --------------------------------------------------------------------------
# Punctuated junctions (E-14 keeps punctuation).
# --------------------------------------------------------------------------
_JUNCTION_PUNCT = re.compile(r"(?:\.\.\.|[.,;:!?])+$")


def _punct_tokens(text: str) -> list[tuple[str, str]]:
    """(word, mark) for each token, quotation marks removed.

    An apostrophe inside a word ("don't") is kept; one that opens or closes a
    quotation is dropped with the other quotation marks. "…" and "..." are
    the same mark.
    """
    t = fold(text).replace("…", "...")
    t = t.replace('"', " ")
    out = []
    for tok in t.split():
        tok = tok.lstrip("'([")
        tok = re.sub(r"'(?=[.,;:!?)\]]*$)", "", tok)
        tok = tok.rstrip(")]")
        m = _JUNCTION_PUNCT.search(tok)
        mark = m.group(0) if m else ""
        word = tok[:len(tok) - len(mark)].strip(_EDGE)
        if not word:
            continue
        mark = "..." if "..." in mark else mark[-1:]
        out.append((word, mark))
    return out


def junctions_of(text: str):
    """Every punctuated junction, "word<mark>next", for a mark in .,;:!? or ...

    Only junctions that CARRY a mark are indexed. An unpunctuated pair is
    already covered by the word shingles.
    """
    toks = _punct_tokens(text)
    for (w, mark), (nxt, _) in zip(toks, toks[1:]):
        if mark:
            yield f"{w}{mark}{nxt}"


def quote_junctions(segment: str):
    """(junction, mark, word, next) for each adjacent pair inside one segment.

    The segment's own last mark is never examined: a quotation's closing
    punctuation is the writer's typography ("here," for "here."), not the
    speaker's.
    """
    toks = _punct_tokens(segment)
    for (w, mark), (nxt, _) in zip(toks, toks[1:]):
        yield f"{w}{mark}{nxt}", mark, w, nxt


# Punctuation that clings to a word and must not decide whether a shingle
# matches. The source carries `"we` and `responsible,"` where a quotation
# carries `we` and `responsible`, and E-14's own test tolerates that because it
# is a SUBSTRING test. A word-shingle index has to strip the same characters at
# both ends, at index time and at query time, or a verbatim quotation reads as
# fabricated. Internal apostrophes are kept, because "don't" is one word.
_EDGE = "\"'\u201c\u201d\u2018\u2019,.;:!?()[]{}-\u2013\u2014"


def words_of(text: str) -> list:
    """Folded words with edge punctuation removed. Empty tokens dropped."""
    return [w for w in (t.strip(_EDGE) for t in fold(text).split()) if w]


def shingles_of(text: str, size: int = SHINGLE_WORDS):
    """Overlapping word shingles of folded, edge-stripped text.

    One widening is accepted here and stated rather than hidden: stripping
    punctuation lets a shingle straddle a sentence boundary, so a span that
    appears only as "... he said. The minister ..." would be cleared as though
    contiguous. E-14's substring test would not clear it. The realistic failure
    E-14 exists to catch is a quotation that appears NOWHERE in the sources,
    and that case is unaffected; the alternative, keeping punctuation in the
    shingles, fails every genuine quotation instead, which is the far worse
    error.
    """
    words = words_of(text)
    if len(words) < size:
        if words:
            yield " ".join(words)
        return
    for i in range(len(words) - size + 1):
        yield " ".join(words[i:i + size])


# --------------------------------------------------------------------------
# Record build / read
# --------------------------------------------------------------------------

def is_stub(full_text: str | None) -> bool:
    """True when a body is already the step-10 stub (297 chars plus "...")."""
    ft = full_text or ""
    return 0 < len(ft) <= STUB_CHARS and ft.endswith("...")


def _bloom_spec(items: set[str], fp: float) -> dict[str, Any]:
    bits, hashes = _bloom_params(len(items), fp)
    bloom = Bloom(bits, hashes)
    for s in sorted(items):
        bloom.add(s)
    return {"bits": bits, "hashes": hashes, "count": len(items), "fp": fp,
            "bloom": bloom.encode()}


def _passages(a: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(key, whole passage, indexed part) for the title, summary and body.

    Each passage has its OWN bound, so a long title or summary can never push
    the part of the body the writer read out of the index.
    """
    out = []
    for k, cap in (("title", PASSAGE_CHARS), ("summary", PASSAGE_CHARS),
                   ("full_text", PER_ARTICLE_CHARS)):
        whole = str(a.get(k) or "").strip()
        out.append((k, whole, whole[:cap]))
    return out


def build_record(cluster_id: str, articles: list[dict[str, Any]],
                 stage: str = STAGE_EXPORT) -> dict[str, Any]:
    """One cluster's sources as a verification index. Stores no article text."""
    rows: list[dict[str, Any]] = []
    all_numbers: set[str] = set()
    all_ordinals: set[str] = set()
    shingle_list: list[str] = []
    pairs: set[str] = set()
    junctions: set[str] = set()
    for a in articles or []:
        parts = _passages(a)
        text = " ".join(whole for _, whole, _ in parts if whole)
        indexed = " ".join(part for _, _, part in parts if part)
        cut = any(len(part) < len(whole) for _, whole, part in parts)
        nums = numbers_in(indexed)
        all_numbers.update(nums)
        all_ordinals.update(ordinals_in(indexed))
        shingle_list.extend(shingles_of(indexed))
        # Title, summary and body are separate passages: a sentence or a
        # punctuated junction must not run from the end of one into the next.
        for _, _, part in parts:
            if not part:
                continue
            pairs.update(f"{n}|{key}" for n, key in context_pairs(part))
            junctions.update(junctions_of(part))
        by = {k: (whole, part) for k, whole, part in parts}
        row = {
            "id": a.get("id"),
            "url": a.get("url"),
            "chars": len(text),
            "bodyChars": len(by["full_text"][0]),
            "bodyIndexed": len(by["full_text"][1]),
            "words": len(words_of(indexed)),
            "truncated": cut,
            "stub": is_stub(a.get("full_text")),
            "numbers": nums,
        }
        # Written only when the summary was cut, which is rare: the two
        # fields on every row cost more than the extra index itself.
        if len(by["summary"][1]) < len(by["summary"][0]):
            row["summaryChars"] = len(by["summary"][0])
            row["summaryIndexed"] = len(by["summary"][1])
        rows.append(row)
    uniq = sorted(set(shingle_list))
    bits, hashes = _bloom_params(len(uniq))
    bloom = Bloom(bits, hashes)
    for s in uniq:
        bloom.add(s)
    return {
        "cluster": cluster_id,
        "format": FORMAT,
        "stage": stage,
        "perArticleChars": PER_ARTICLE_CHARS,
        "budget": "per-passage",
        "truncated": any(r["truncated"] for r in rows),
        "numbers": sorted(all_numbers, key=lambda s: (len(s), s)),
        "ordinals": sorted(all_ordinals, key=int),
        # Numbers glued to a unit ("30km") are indexed (2026-12-07). A record
        # without this key predates that and cannot confirm their absence.
        "units": True,
        # Numbers spelled out and day ordinals are read (2026-12-25). A record
        # without this key cannot confirm the absence of a spelled number.
        "spelled": True,
        "quotes": {
            "shingleWords": SHINGLE_WORDS,
            "bits": bits,
            "hashes": hashes,
            "count": len(uniq),
            "fp": BLOOM_FP,
            "bloom": bloom.encode(),
        },
        "contexts": _bloom_spec(pairs, CONTEXT_FP),
        "junctions": _bloom_spec(junctions, BLOOM_FP),
        "articles": rows,
    }


def row_covers_writer(row: dict[str, Any],
                      window: int = WRITER_BODY_CHARS) -> bool:
    """Whether one article row's index holds everything the writer read of it.

    The writer reads the title, then a sentence-bounded excerpt of at most
    `window` characters of the body, or the whole RSS summary when there is no
    body. A row that falls short of that cannot confirm an absence: the number
    may sit in the part the writer read and the index did not.

    A row written before 2026-12-07 has no `bodyIndexed`: title, summary and
    body shared one PER_ARTICLE_CHARS budget in that order, so the body got
    the budget less the rest.
    """
    body = int(row.get("bodyChars") or 0)
    if "bodyIndexed" in row:
        if body:
            return int(row.get("bodyIndexed") or 0) >= min(body, window)
        # `summaryIndexed` is written only when the summary was cut.
        return "summaryIndexed" not in row or (
            int(row.get("summaryIndexed") or 0) >= int(row.get("summaryChars") or 0))
    if body:
        nonbody = max(0, int(row.get("chars") or 0) - body)
        return PER_ARTICLE_CHARS - nonbody >= min(body, window)
    # No body: the writer read the summary whole, and a cut row lost some of it.
    return not row.get("truncated")


def keep_existing(existing: dict[str, Any] | None, article_ids) -> bool:
    """Whether the export should keep a record Stage 2 already wrote.

    Kept when it was built before truncation and covers every article the
    cluster now links. Rebuilding it from the database after step 10 would
    replace an index of whole bodies with an index of 300-character stubs,
    which is the defect this ordering exists to prevent.
    """
    if not existing or existing.get("stage") != STAGE_PRE:
        return False
    have = {a.get("id") for a in existing.get("articles") or []}
    return set(article_ids) <= have


def write_record(build_dir: pathlib.Path, record: dict[str, Any]) -> pathlib.Path:
    out = pathlib.Path(build_dir) / DIRNAME
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{record['cluster']}.json"
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return path


def _bloom_of(spec: dict | None) -> "Bloom | None":
    if not spec or not spec.get("bloom"):
        return None
    return Bloom.decode(int(spec["bits"]), int(spec["hashes"]), spec["bloom"])


class Verifier:
    """Answers the questions E-13 and E-14 ask, and nothing else.

    `truncated` means the index does not cover the whole of every source, so a
    negative answer is "cannot confirm" rather than "absent". A caller must not
    turn that into an accusation.

    A format-2 record predates decimals, contexts and junctions. Its capability
    flags say so, and the rules skip those questions rather than accuse.
    """

    __slots__ = ("numbers", "_bloom", "_size", "truncated", "present",
                 "_ctx", "_junc", "decimals", "ordinals", "units", "spelled")

    def __init__(self, record: dict[str, Any] | None):
        self.present = bool(record)
        rec = record or {}
        self.numbers = set(rec.get("numbers") or ())
        self.truncated = bool(rec.get("truncated"))
        q = rec.get("quotes") or {}
        self._size = int(q.get("shingleWords") or SHINGLE_WORDS)
        self._bloom = _bloom_of(q)
        self._ctx = _bloom_of(rec.get("contexts"))
        self._junc = _bloom_of(rec.get("junctions"))
        self.decimals = int(rec.get("format") or 0) >= 3
        # None, not empty, for a record that predates the key: unknown.
        self.ordinals = set(rec["ordinals"]) if "ordinals" in rec else None
        # False for a record that predates glued-unit numbers ("30km").
        self.units = bool(rec.get("units"))
        # False for a record that predates spelled numbers and day ordinals.
        self.spelled = bool(rec.get("spelled"))

    @property
    def contexts(self) -> bool:
        return self._ctx is not None

    @property
    def punctuation(self) -> bool:
        return self._junc is not None

    def has_number(self, n: str) -> bool:
        return str(n) in self.numbers

    def has_pair(self, n: str, key: str) -> bool:
        return self._ctx is not None and f"{n}|{key}" in self._ctx

    def has_junction(self, junction: str) -> bool:
        return self._junc is not None and junction in self._junc

    def has_span(self, text: str) -> bool:
        """True when every consecutive shingle of `text` is in the index.

        Requiring all of them is what drives the false-positive rate down to
        BLOOM_FP ** k for a span of k shingles.
        """
        if self._bloom is None:
            return False
        shingles = list(shingles_of(text, self._size))
        if not shingles:
            return False
        return all(s in self._bloom for s in shingles)


class TextIndex:
    """The same questions over source text still held in memory.

    Built with this module's own extraction, so the write-time answer and the
    after-the-fact answer from a persisted record cannot drift apart. Passages
    are separated by newlines, as `build_record` separates title, summary and
    body.
    """

    __slots__ = ("numbers", "_folded", "_pairs", "_junc", "truncated",
                 "present", "decimals", "contexts", "punctuation", "ordinals",
                 "units", "spelled", "num_sentences")

    def __init__(self, text: str):
        text = text or ""
        self.numbers = set(numbers_in(text))
        self.ordinals = set(ordinals_in(text))
        self._folded = fold(text)
        passages = [p for p in re.split(r"\n", text) if p.strip()]
        self._pairs = {f"{n}|{k}" for p in passages for n, k in context_pairs(p)}
        # Every source sentence that carries a number, as (numbers, names,
        # words), held in memory only and never persisted: what E-13's strong
        # misattachment form reads (standard._misattached). A Verifier over a
        # committed index has no such attribute, which is how the rule knows
        # it can only report there, never cut.
        self.num_sentences = []
        for p in passages:
            for sent in sentences_of(p):
                nums = set(numbers_in(sent))
                if nums:
                    self.num_sentences.append(
                        (nums, proper_names(sent), context_words(sent)))
        self._junc = {j for p in passages for j in junctions_of(p)}
        self.truncated = False
        self.present = bool(self._folded)
        self.decimals = True
        self.contexts = True
        self.punctuation = True
        self.units = True
        self.spelled = True

    def has_number(self, n: str) -> bool:
        return str(n) in self.numbers

    def has_pair(self, n: str, key: str) -> bool:
        return f"{n}|{key}" in self._pairs

    def has_junction(self, junction: str) -> bool:
        return junction in self._junc

    def has_span(self, text: str) -> bool:
        return fold(text).strip(" ,.;:!?-") in self._folded


def load_verifier(build_dir: pathlib.Path, cluster_id: str) -> Verifier:
    """The verification index for a cluster.

    A Verifier with `present` False means no record exists, and a caller
    running E-13 or E-14 must skip rather than accuse.
    """
    path = pathlib.Path(build_dir) / DIRNAME / f"{cluster_id}.json"
    if not path.exists():
        return Verifier(None)
    return Verifier(json.loads(path.read_text(encoding="utf-8")))
