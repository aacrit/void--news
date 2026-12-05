"""One sentence splitter for every text that is read aloud or cut into turns.

2026-12-05: the On Air script cut a story's first sentence at an initial
("... clearing the way for the John F.") and split passages between the two
anchors at abbreviations ("the 10th U.S. / Circuit Court", "1:00 p.m. /
Central Time"). Each caller had its own ``(?<=[.!?])\\s+`` split. This module
is the one splitter; ``briefing.radio_script_generator._sentences`` (and so
the whole On Air script builder), the brief's TL;DR repair and pacing metrics,
and the Orpheus engine's unit split use it.

THE HEURISTIC (conservative: when in doubt, do not end the sentence; a
sentence wrongly joined to the next is read whole, a sentence wrongly cut is a
falsehood on air):

* A candidate boundary is ``.``, ``!`` or ``?`` (plus any closing quote or
  bracket) followed by whitespace and then an upper-case letter or an opening
  quote. A lower-case word or a digit after the stop never starts a sentence
  ("a.m. local time", "No. 1", "Vol. 3").
* ``!`` and ``?`` always end the sentence there. So does an ellipsis.
* After ``.`` the word before the stop decides:
    - a personal title (Mr., Mrs., Dr., Gen., Sen., Rep., Gov., Lt., Col.,
      Sgt., Capt. ...) never ends a sentence: a name follows it;
    - an initial (one letter: "John F.", "J. K."), a dotted abbreviation
      ("U.S.", "U.K.", "D.C.", "U.N.", "a.m.", "p.m.") or a listed
      abbreviation (Inc., Co., Corp., Ltd., Jr., Sr., St., Mt., Ft., vs.,
      etc., the month abbreviations) ends the sentence only when the next
      word plainly starts a new one: it is in ``STARTERS`` (The, He, But,
      On, ...) and is not itself an initial. A dotted or listed abbreviation
      also ends it before an opening double quote.
    - any other word ends the sentence.
* Decimals and times ("3.5", "1:00") carry no whitespace after the dot and
  are never candidates.

``split_sentences`` never changes a character: the pieces, joined by one
space, are the input with its whitespace collapsed.
"""

from __future__ import annotations

import re

# A name always follows these; they never end a sentence.
TITLES = frozenset("""
mr mrs ms messrs dr prof gen sen rep gov lt col sgt capt cpl pvt maj adm cmdr
rev hon pres supt det insp amb sir
""".split())

# These may end a sentence; they do only before a plain sentence start.
ABBREVIATIONS = frozenset("""
inc co corp ltd bros jr sr st mt ft vs etc approx dept est ave blvd
jan feb mar apr jun jul aug sep sept oct nov dec
""".split())

# Words that plainly start a sentence (capitalised as written). A proper noun
# after "U.S." ("Circuit", "District", "Central") is not here, on purpose.
STARTERS = frozenset("""
The A An And But Or So Yet Nor For
He She It They We You His Her Its Their Our My Your
This That These Those There Here Then Now Today Yesterday Tomorrow
In On At By From With After Before During Since Until Under Over
When While Where Why How What Who Whom Whose Which Whether
If As Although Though Because Unless
Still Meanwhile However Instead Also Earlier Later Last Next Both Neither Some Many Most Few
No Not None Neither Each Every All Such
""".split())

_CANDIDATE_RE = re.compile(r"([.!?…]+)([\"'”’)\]]*)(\s+)(?=[\"“‘'(\[]?[A-Z])")
_OPENERS = "\"'“‘(["
_CLOSERS = "\"'”’)]"
_DOTTED_RE = re.compile(r"(?:[A-Za-z]{1,2}\.)+[A-Za-z]{1,2}")


def word_class(word: str) -> str:
    """What the word before a full stop is: 'title', 'initial', 'dotted',
    'abbreviation' or 'word'. `word` is written without its final stop."""
    w = word.lstrip(_OPENERS)
    if not w:
        return "word"
    if len(w) == 1 and w.isalpha():
        return "initial"
    if _DOTTED_RE.fullmatch(w):
        return "dotted"
    low = w.lower()
    if low in TITLES and w[0].isupper():
        return "title"
    if low in ABBREVIATIONS:
        return "abbreviation"
    return "word"


def _next_token(rest: str) -> str:
    m = re.match(r"\S+", rest)
    return m.group(0) if m else ""


def _starts_sentence(cls: str, nxt: str) -> bool:
    """After a word of class `cls` and a full stop, does `nxt` begin a new sentence?"""
    if cls == "word":
        return True
    if cls == "title":
        return False
    if nxt and nxt[0] in "\"“" and cls != "initial":
        return True
    bare = nxt.lstrip(_OPENERS)
    if bare.endswith("."):          # "J. A. Smith": the next word is itself an initial
        return False
    bare = bare.rstrip(",;:" + _CLOSERS)
    return bare in STARTERS


def is_boundary(before: str, after: str) -> bool:
    """Does a sentence end between `before` and `after`?

    False when `before` has no closing stop (an unclosed sentence continues).
    """
    b = before.rstrip()
    a = after.lstrip()
    if not b:
        return True
    if not a:
        return sentence_end_kind(b) in (None, "abbreviation")
    joined = b + " " + a
    for m in _CANDIDATE_RE.finditer(joined, max(0, len(b) - 12)):
        if m.start(3) == len(b):
            return _decide(joined, m)
    return False


def _decide(text: str, m: re.Match) -> bool:
    punct = m.group(1)
    if punct[-1] in "!?…" or len(punct) > 1:
        return True
    head = text[:m.start(1)]
    word = head.rsplit(None, 1)[-1] if head.strip() else ""
    if head and head[-1].isspace():
        word = ""
    return _starts_sentence(word_class(word), _next_token(text[m.end():]))


def split_sentences(text: str) -> list[str]:
    """The text's sentences, in order, characters unchanged (whitespace collapsed)."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    out: list[str] = []
    start = 0
    for m in _CANDIDATE_RE.finditer(text):
        if _decide(text, m):
            piece = text[start:m.start(3)].strip()
            if piece:
                out.append(piece)
            start = m.end()
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def sentence_end_kind(text: str) -> str | None:
    """How a passage ends, for the On Air seal.

    None: on a plain sentence end. 'unclosed': no closing stop at all.
    'initial' / 'title': on a stop that never (or almost never) ends a
    sentence, so the passage was cut. 'abbreviation': on a dotted or listed
    abbreviation, which may be a real end ("moved to the U.S.") or a cut
    ("the 10th U.S."); the caller decides from the next passage or the source.
    """
    t = str(text or "").rstrip().rstrip(_CLOSERS).rstrip()
    if not t:
        return None
    if t[-1] in "!?…":
        return None
    if t[-1] != ".":
        return "unclosed"
    if t.endswith(".."):
        return None
    head = t[:-1]
    word = head.rsplit(None, 1)[-1] if head.strip() else ""
    cls = word_class(word)
    if cls in ("initial", "title"):
        return cls
    if cls in ("dotted", "abbreviation"):
        return "abbreviation"
    return None
