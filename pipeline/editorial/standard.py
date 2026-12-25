"""The editorial standard: one implementation, two consumers.

Every rule in docs/EDITORIAL-STANDARD.md lives here as a pure function with a
stable ID. The PIPELINE calls it before a summary is stored, and the
SERVED-OUTPUT GATE (scripts/verify_production.py) calls the same functions
against the HTML production actually serves. Before this module the two sides
had drifted: the gate's orphan-clause regex used a lookbehind and the
pipeline's was anchored, the gate vendored a copy of the clusterer's title
stemmer with a hand-sync note, and the pipeline REPAIRED silently where the
gate FAILED loudly, so nothing counted how often a repair fired.

CONSTRAINTS, all load-bearing:

  * stdlib only. .github/workflows/verify-production.yml installs nothing but
    nltk, so this module must not import cluster_summarizer (which pulls the
    Gemini client) or story_cluster (spaCy). nltk is used when present and
    falls back to a suffix stripper when it is not.
  * importable both ways. main.py puts pipeline/ on sys.path and imports
    `editorial.standard`; the gate and the tests put the repo root on sys.path
    and import `pipeline.editorial.standard`.
  * pure. No I/O, no network, no DB, no model. Same text in, same findings out.

Statuses: ENFORCED rules fail the build. ADVISORY rules are implemented and
reported but do not fail, pending CEO review of the standard; --strict promotes
them. L-* rules need the model and are declared here, not implemented.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable, NamedTuple

# The grounded rules (E-13, E-14, E-17) share their extraction with the index
# that records the sources after the run, so the write-time answer and the
# after-the-fact answer are one implementation. grounding.py is stdlib only.
try:
    from . import grounding as _grounding
except ImportError:  # pragma: no cover - loaded as a top-level module
    import grounding as _grounding  # type: ignore[no-redef]

# ---------------------------------------------------------------------------
# Finding
# ---------------------------------------------------------------------------


class Finding(NamedTuple):
    id: str
    message: str

    def __str__(self) -> str:  # pragma: no cover - display only
        return f"{self.id} {self.message}"


ENFORCED = "enforced"
ADVISORY = "advisory"


# ---------------------------------------------------------------------------
# Title stemming. Moved here from scripts/verify_production.py, which carried a
# vendored copy plus a comment asking the next person to keep it in sync with
# clustering/story_cluster.py by hand.
# ---------------------------------------------------------------------------
TITLE_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "has", "have", "had", "its", "it", "as", "after", "over", "up", "that",
    "this", "not", "no", "says", "said", "new", "amid", "more", "than",
    "about", "how", "what", "why", "who", "when", "where", "which",
    "will", "would", "could", "should", "may", "might", "can",
    "reports", "report", "sources", "according", "also", "first",
    "two", "one", "three", "us", "announces", "while",
})

try:  # Porter when available (CI installs nltk); a stripper otherwise.
    from nltk.stem import PorterStemmer as _PorterStemmer

    _STEMMER = _PorterStemmer()

    def _stem(word: str) -> str:
        try:
            return _STEMMER.stem(word)
        except Exception:
            return word
except Exception:  # pragma: no cover - nltk missing

    def _stem(word: str) -> str:
        for suf in ("ations", "ation", "ing", "ies", "edly", "ed", "es", "s"):
            if len(word) > len(suf) + 2 and word.endswith(suf):
                return word[: -len(suf)]
        return word


# A possessive is the same word. The token regex keeps the apostrophe inside
# the word, so "Germany's" stems to "germany'" and never matches "German" or
# "Germany"; "Iran's" never matches "Iran". Strip it before stemming.
#
# This is the same defect the daily brief's continuing-story matcher had in
# rev 57 ("iran's"/"leader's" never matched "iran"/"leader", so every brief
# reported 0 continuing stories). It was fixed there and reintroduced here,
# which is the argument for one tokenizer rather than three.
_POSSESSIVE = re.compile(r"['\u2019]s?$")


def title_stem_sequence(title: str) -> list[str]:
    """Content-word stems of a headline IN ORDER, stopwords removed.

    Same tokenizer as title_word_stems, which is the point: the merge gate
    needs to know whether two shared stems are adjacent words of one phrase
    ("White House", "Prime Minister"), and a set cannot answer that. Deriving
    both from one loop keeps the possessive and hyphen handling identical, the
    defect rev 65 recorded when three tokenizers drifted apart.
    """
    out: list[str] = []
    for w in re.findall(r"[a-z0-9](?:[a-z0-9'\u2019-]*[a-z0-9])?",
                        (title or "").lower().replace("\u2019", "'")):
        w = _POSSESSIVE.sub("", w)
        if w in TITLE_STOPWORDS or len(w) < 2:
            continue
        out.append(_stem(w))
    return out


def title_word_stems(title: str) -> set[str]:
    """Content-word stems of a headline (stopwords removed, Porter-stemmed)."""
    return set(title_stem_sequence(title))


# ---------------------------------------------------------------------------
# Shared text helpers
# ---------------------------------------------------------------------------
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“‘'])")
_QUOTED_SPAN = re.compile(r'["“][^"”“]*["”]|[‘][^’]*[’]')


def sentences(text: str) -> list[str]:
    """Sentences, not split after "Mr.", "Gen." or an initial ("U.S.", "D.").

    Until 2026-11-19 this split after every full stop, so "U.S. Solicitor
    General D. John Sauer argued..." was three sentences: "U.S.", "Solicitor
    General D." and "John Sauer argued...". E-13 confirmed the third as wrong,
    cut-and-publish removed it, and the Nov 17 front page led with the orphan
    "U.S. Solicitor General D." The merge rule is grounding's (one definition
    of an abbreviation for every splitter that reads a card).
    """
    out: list[str] = []
    for piece in _SENTENCE_SPLIT.split((text or "").strip()):
        piece = piece.strip()
        if not piece:
            continue
        if out and _grounding._ABBREV_END.search(out[-1]):
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return out


def outside_quote_spans(text: str) -> list[str]:
    """The parts of `text` that sit OUTSIDE any quotation.

    Tracks straight and curly double quotes and curly single quotes. Straight
    apostrophes are deliberately not treated as quotation marks: "Zambia's"
    would open a span that never closes.
    """
    out: list[str] = []
    last = 0
    for m in _QUOTED_SPAN.finditer(text or ""):
        out.append(text[last:m.start()])
        last = m.end()
    out.append((text or "")[last:])
    return out


def _ctx(text: str, needle: str, width: int = 55) -> str:
    i = text.find(needle)
    if i < 0:
        return text[:width]
    return "..." + text[max(0, i - width // 2): i + len(needle) + width // 2] + "..."


# ---------------------------------------------------------------------------
# S: structural
# ---------------------------------------------------------------------------
MIN_SUMMARY_CHARS = 300
STORY_HREF_RE = re.compile(
    r"^(?:/void--news)?/story/"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/$"
)
_TERMINAL = ('.', '!', '?', '”', '"', '’', "'", ')')
_DOUBLED_WORD = re.compile(r"\b([A-Z][a-z]+)\1\b")
_ABBREV_SPACING = re.compile(r"\bU\. S\.|\bU\. K\.|\bU\. N\.|\bE\. U\.|\d\. \d|\. [”’]")


def s01_href_shape(href: str) -> list[Finding]:
    if not href:
        return [Finding("S-01", "card has no story link")]
    if not STORY_HREF_RE.match(href):
        return [Finding("S-01", f'link is not /story/<uuid>/: "{href}"')]
    return []


def s02_summary_length(summary: str) -> list[Finding]:
    n = len(summary or "")
    if 0 < n < MIN_SUMMARY_CHARS:
        return [Finding("S-02", f'summary is {n} chars (min {MIN_SUMMARY_CHARS}): "{summary[:90]}"')]
    return []


def s03_terminal_punctuation(summary: str) -> list[Finding]:
    s = (summary or "").strip()
    if s and not s.endswith(_TERMINAL):
        return [Finding("S-03", f'summary does not end in terminal punctuation: "...{s[-60:]}"')]
    return []


def s04_quote_balance(summary: str) -> list[Finding]:
    text = summary or ""
    straight = text.count('"')
    if straight % 2:
        return [Finding("S-04", f'unbalanced straight quote ({straight} marks): "{text[:90]}"')]
    if text.count("“") != text.count("”"):
        return [Finding("S-04",
                        f'unbalanced curly quotes ({text.count(chr(0x201c))} open, '
                        f'{text.count(chr(0x201d))} close): "{text[:90]}"')]
    return []


# S-07: "an" before a consonant SOUND, or "a" before a vowel sound.
#
# "Russia Foils an Ukrainian plot" shipped on 2026-09-10, and "an Ukrainian
# contact" in the same card. Third report of the same shape.
#
# The article is chosen by the SOUND of the next word, not its first letter, so
# no regex over vowel letters can decide this. "an umbrella" is right and "an
# Ukrainian" is wrong, and both start with u. The only honest implementation is
# a list of the words where letter and sound disagree, which is short because
# the disagreement is systematic: the /juː/ onset (Ukrainian, European, united,
# unique, university, user), the /w/ onset (one, once), and on the other side
# the silent h (hour, honest, heir) and the letter-named acronyms (FBI, MP).
#
# Kept deliberately narrow. A word not on either list is not judged, because a
# wrong flag here trains the desk to ignore S-rules, and these are the words
# that actually recur in wire copy.
_A_NOT_AN = frozenset("""
ukraine ukrainian ukrainians european europeans euro euros eurozone
eulogy euphemism eucalyptus united unified unique union unions unit units
uniform uniformed universal universe university universities usage use used
useful useless user users usual usually utility utilities utopia utopian
uranium urinal ubiquitous unilateral unilaterally unanimous unanimously
one once
""".split())

# Vowel sound behind a consonant letter, or a letter-named acronym onset.
_AN_NOT_A = frozenset("""
hour hours hourly honest honestly honesty honor honors honorable honour
honours honourable heir heirs heiress
""".split())
# Letter-named acronyms ("an FBI agent", "an MP") are NOT judged. Deciding
# between them and acronyms said as a word needs a pronunciation dictionary
# this module may not carry: over the archive, an onset-letter rule flagged
# "a NATO ally" 9 times, "a FIFA spokesperson" twice, and "a MAGA incumbent",
# all of them correct English, against no true positives at all. Recorded so
# it is not retried. The vowel-sound side is the explicit list above.

_ARTICLE_PAIR = re.compile(r"\b([Aa]n?)\s+([A-Za-z][A-Za-z.'\u2019-]*)")


def s07_article_agreement(text: str) -> list[Finding]:
    out: list[Finding] = []
    for m in _ARTICLE_PAIR.finditer(text or ""):
        art, word = m.group(1), m.group(2)
        low = word.lower().strip(".'\u2019-")
        if art.lower() == "an" and low in _A_NOT_AN:
            out.append(Finding(
                "S-07",
                f'"an {word}" should be "a {word}": '
                f'"{_ctx(text, m.group(0))}"'))
        elif art.lower() == "a" and low in _AN_NOT_A:
            out.append(Finding(
                "S-07",
                f'"a {word}" should be "an {word}": '
                f'"{_ctx(text, m.group(0))}"'))
    return out


def s05_doubled_words(text: str) -> list[Finding]:
    return [Finding("S-05", f'doubled word "{m.group(0)}": "{_ctx(text, m.group(0))}"')
            for m in _DOUBLED_WORD.finditer(text or "")]


def s06_abbrev_spacing(text: str) -> list[Finding]:
    return [Finding("S-06", f'broken spacing "{m.group(0)}": "{_ctx(text, m.group(0))}"')
            for m in _ABBREV_SPACING.finditer(text or "")]


# ---------------------------------------------------------------------------
# E: editorial
# ---------------------------------------------------------------------------
# NOTE the apostrophe. Summaries carry the typographic U+2019, not the straight
# ASCII quote, so a pattern written with ' silently matches nothing in real
# copy. On 2026-09-09 card 12 shipped "at a certain point, I'd like to wake up
# in the morning and not look at their cellphone" with a curly apostrophe, and
# the post-deploy gate printed "[ ok ] voice: no first-person pronoun outside
# quotes (E-03)". e03 normalises the character before matching, so both forms
# are seen; bare "I" is matched too, which is how that sentence announces
# itself once "my" has already been rewritten to "their".
_FIRST_PERSON = [
    re.compile(r"\b(?:we|our|ours|ourselves|my|mine|myself)\b", re.I),
    re.compile(r"\bus\b"),                       # lowercase only: "US" is a country
    re.compile(r"\b(?:we|I)'(?:m|re|ve|ll|d)\b", re.I),
    re.compile(r"\bI\b"),                        # case-sensitive: the pronoun only
]


def _straight(text: str) -> str:
    """Typographic apostrophes and quotes normalised to their ASCII forms."""
    return (text or "").replace("\u2019", "'").replace("\u2018", "'")
_SECOND_PERSON = re.compile(r"\b(?:your|yours|yourself|yourselves)\b", re.I)
# Scanned over the RAW text, not per sentence: `sentences()` splits only before
# a capital letter, so a lowercase orphan clause stays glued to the sentence
# before it and a per-sentence anchored match can never see it. That is exactly
# the defect shape (the tail of a sentence whose head was dropped), so the
# lookbehind is the rule, matching the gate's original semantics.
_SUBORDINATING = re.compile(
    r"(?<=[.!?]\s)(?:when|where|which|while|although|though|because|since|"
    r"unless|whereas|wherein|whereby|if|after|before|as)\b"
)
_SUBORDINATING_START = re.compile(
    r"^(?:when|where|which|while|although|though|because|since|"
    r"unless|whereas|wherein|whereby|if|after|before|as)\b"
)


def e03_first_person_outside_quotes(summary: str) -> list[Finding]:
    out: list[Finding] = []
    for gap in outside_quote_spans(_straight(summary or "")):
        for rx in _FIRST_PERSON:
            m = rx.search(gap)
            if m:
                out.append(Finding(
                    "E-03",
                    f'first-person "{m.group(0)}" outside quotes: "{_ctx(gap, m.group(0))}"'))
                break
    return out


def e04_orphan_subordinate(summary: str) -> list[Finding]:
    text = summary or ""
    out = [Finding("E-04",
                   f'clause opens on "{m.group(0)}" after a full stop: '
                   f'"{_ctx(text, m.group(0))}"')
           for m in _SUBORDINATING.finditer(text)]
    m0 = _SUBORDINATING_START.match(text.strip())
    if m0:
        out.append(Finding("E-04",
                           f'summary opens on "{m0.group(0)}": "{text[:80]}"'))
    return out


def e11_second_person_outside_quotes(summary: str) -> list[Finding]:
    out: list[Finding] = []
    for gap in outside_quote_spans(summary or ""):
        m = _SECOND_PERSON.search(gap)
        if m:
            out.append(Finding(
                "E-11",
                f'second-person "{m.group(0)}" outside quotes: "{_ctx(gap, m.group(0))}"'))
    return out


# --- E-05: reputational claims -------------------------------------------
_REPUTATIONAL = re.compile(
    r"\b(?:is|was|are|were)\s+(?:a\s+|an\s+|the\s+)?(?:convicted\s+|alleged\s+|suspected\s+)?"
    r"(terrorist|rapist|p(?:a?e)dophile|murderer|fraudster|abuser|molester|criminal|extremist)\b",
    re.I,
)
_CRIMINAL_ALLEGATION = re.compile(
    r"\b(accused of|charged with|indicted (?:for|on)|convicted of|found guilty of|"
    r"pleaded guilty|pled guilty|arrested for|perpetrat(?:ed|or))\b", re.I,
)
_ATTRIBUTION_CUE = re.compile(
    r"\b(accord(?:ing)? to|reported by|as reported|said|says|stated|stating|"
    r"told\s+[A-Z]|per\s+[A-Z]|alleged by|prosecutors|indictment|police said|"
    r"court (?:documents|filings|records)|lawsuit|complaint|wrote|posted|announced)\b", re.I,
)
# A hedge names nobody. "Reportedly" was in the cue list above until
# 2026-09-21, so "Defense Department staffers reportedly likened Jennifer to
# Yoko Ono" satisfied E-05 while attributing the claim to no one (brand audit
# F-14). VOICE-BRAND II: attribute or abstain. A sentence whose only cover is
# one of these goes to E-15, advisory for now, so the numbers exist before it
# is made to fail the build.
_HEDGE_CUE = re.compile(
    r"\b(reportedly|allegedly|(?:is|are|was|were)\s+said\s+to)\b", re.I,
)
_QUOTE_PRESENT = re.compile(r'["“][^"”]{3,}["”]')


def _bare_reputational_sentences(summary: str):
    """Sentences carrying a reputational or criminal claim with no real
    attribution and no quotation, tagged with whether a hedge stands in."""
    for sent in sentences(summary or ""):
        if not (_REPUTATIONAL.search(sent) or _CRIMINAL_ALLEGATION.search(sent)):
            continue
        if _ATTRIBUTION_CUE.search(sent) or _QUOTE_PRESENT.search(sent):
            continue
        yield sent, bool(_HEDGE_CUE.search(sent))


def e05_reputational_attribution(summary: str) -> list[Finding]:
    out: list[Finding] = []
    for sent, hedged in _bare_reputational_sentences(summary):
        if hedged:
            continue  # E-15 judges these, advisory, until the standard promotes it
        out.append(Finding("E-05",
                           f'reputational or criminal claim with no attribution: "{sent[:110]}"'))
    return out


def e15_hedge_is_not_attribution(summary: str) -> list[Finding]:
    out: list[Finding] = []
    for sent, hedged in _bare_reputational_sentences(summary):
        if not hedged:
            continue
        hedge = _HEDGE_CUE.search(sent).group(1)
        out.append(Finding("E-15",
                           f'"{hedge}" stands in for attribution on a reputational claim; '
                           f'name who reports it or cut it: "{sent[:110]}"'))
    return out


# --- E-07: contested terminology -----------------------------------------
# Symmetric by design: it neutralises loaded phrasing from either direction,
# the same principle as the clusterer's contested-headline lexicon. Each entry
# is (pattern, neutral construction). Word boundaries throughout: "regime"
# must not match "Foot Regiment", and the migrant sense of "invasion" is
# distinguished from the military one by the words around it.
CONTESTED_TERMS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bterror regime\b", re.I), "government"),
    (re.compile(r"\bIslamic terror\b", re.I), "the attacks, named plainly"),
    (re.compile(r"\bterrorists?\b", re.I), "fighters, militants, or the charge as filed"),
    (re.compile(r"\billegal aliens?\b|\billegals\b", re.I), "undocumented migrants"),
    (re.compile(r"\bopen borders\b", re.I), "the border policy, described"),
    (re.compile(r"\bpro-abortion\b", re.I), "abortion-rights"),
    (re.compile(r"\bpro-life\b", re.I), "anti-abortion"),
    (re.compile(r"\bforced birth\b", re.I), "the abortion restriction, described"),
    (re.compile(r"\bgender ideology\b", re.I), "the policy, named"),
    (re.compile(r"\btrans genocide\b", re.I), "the legislation, described"),
    (re.compile(r"\bthugs?\b", re.I), "the people, described"),
    (re.compile(r"\bfreedom fighters?\b", re.I), "fighters"),
    (re.compile(r"\binvasion\b(?=[^.]{0,60}\b(?:migrant|immigrant|border|caravan)s?\b)", re.I),
     "the arrivals, counted"),
    (re.compile(r"\b(?:migrant|immigrant)s?\b(?=[^.]{0,60}\binvasion\b)", re.I),
     "the arrivals, counted"),
]
_NAMED_SPEAKER = re.compile(
    r"\b(?:said|says|stated|told|called|posted|wrote|argued|claimed|described|"
    r"accord(?:ing)? to|denounced|condemned|labell?ed|referred to|reported)\b", re.I,
)


def e07_contested_terminology(summary: str) -> list[Finding]:
    """Flag a contested term in Void's own voice: outside quotation marks AND
    with no attribution cue anywhere in its sentence."""
    out: list[Finding] = []
    for sent in sentences(summary or ""):
        if _NAMED_SPEAKER.search(sent):
            continue
        unquoted = " ".join(outside_quote_spans(sent))
        for rx, neutral in CONTESTED_TERMS:
            m = rx.search(unquoted)
            if m:
                out.append(Finding(
                    "E-07",
                    f'"{m.group(0)}" in Void\'s voice, unquoted and unattributed '
                    f'(neutral: {neutral}): "{sent[:90]}"'))
                break
    return out


# --- E-08: unattributed passive evaluation --------------------------------
_PASSIVE_EVAL = re.compile(
    r"\b(?:is|are|was|were)\s+(?:described|seen|viewed|regarded|considered|"
    r"characteri[sz]ed|portrayed|painted)\s+as\b", re.I,
)


def e08_passive_evaluation(summary: str) -> list[Finding]:
    out: list[Finding] = []
    for sent in sentences(summary or ""):
        m = _PASSIVE_EVAL.search(" ".join(outside_quote_spans(sent)))
        if m and not re.search(r"\bby\s+[A-Z]", sent):
            out.append(Finding("E-08",
                               f'"{m.group(0)}" with no one doing the describing: "{sent[:90]}"'))
    return out


# --- E-09: absence of information -----------------------------------------
# The strict phrase list misses the real shape entirely: the 09-06 Bolivia card
# scored 0 of 8 on it while saying "have not been immediately released",
# "remains under investigation", "still being evaluated" and "based on initial
# reports". This vocabulary is the summarizer's own _UNKNOWN_PADDING_RE set.
ABSENCE_RE = re.compile(
    r"\b(?:"
    r"ha(?:s|ve) not been (?:immediately )?(?:released|disclosed|confirmed|identified|determined)"
    r"|not yet (?:been )?(?:released|known|confirmed|clear|determined|identified)"
    r"|remains? (?:under investigation|unclear|unknown)"
    r"|investigations? (?:is|are|remain|remains|continue|continues) (?:ongoing|underway)"
    r"|investigations? are ongoing"
    r"|still being (?:evaluated|assessed|determined|investigated)"
    r"|(?:is|are) based on initial reports"
    r"|no (?:further )?(?:details|information|comment|word|explanation)"
    r"|did not (?:say|specify|disclose|provide|respond)"
    r"|could not be (?:confirmed|verified|reached|determined)"
    r"|not immediately (?:available|clear|known)"
    r"|the (?:exact )?cause .{0,30}(?:remains|is) (?:under investigation|unclear|unknown)"
    r"|yet to be (?:determined|released|confirmed)"
    r"|unclear|unknown"
    r")\b", re.I,
)
ABSENCE_MAX_SENTENCES = 3
ABSENCE_MAX_RATIO = 0.25
ABSENCE_MIN_SENTENCES_FOR_RATIO = 6


def e09_absence_of_information(summary: str) -> list[Finding]:
    sents = sentences(summary or "")
    if not sents:
        return []
    hits = [s for s in sents if ABSENCE_RE.search(s)]
    n, total = len(hits), len(sents)
    ratio = n / total
    if n >= ABSENCE_MAX_SENTENCES or (
        total >= ABSENCE_MIN_SENTENCES_FOR_RATIO and ratio >= ABSENCE_MAX_RATIO
    ):
        return [Finding(
            "E-09",
            f"{n} of {total} sentences assert absence of information "
            f"({ratio:.0%}): \"{hits[0][:80]}\"")]
    return []


# E-12: a sentence that shares no vocabulary with any other sentence.
#
# On 2026-09-10 the Colombia gun-permit card carried, between a Rubio quote and
# the Daily Caller no-comment line: "The judge ruled the images could be
# harmful to minors." No judge, no images and no minors appear anywhere else in
# that summary or that story. It is a recurring class, not a one-off: "when she
# won a Hayward City Council seat in 2018" on 08-21, "375 million into
# Saddam-era Iraq" on 08-18, "We're making history," on 08-25.
#
# The obvious rule, flagging a sentence whose NAMED ENTITIES appear nowhere
# else, was measured over all 1,375 archived summaries and rejected. It misses
# this defect outright, because "The judge ruled the images could be harmful to
# minors" contains no named entity at all, and it fires on 2,844 sentences,
# 2.07 per summary, almost all of them ordinary reporting: "Chip Roy, R-Texas,
# questioned how the proposal would be funded" introduces a new name because
# that is what a news sentence does. Recorded so it is not retried.
#
# Shared vocabulary catches it. Over the same 1,375 summaries this fires 218
# times, 0.16 per summary, and it does catch the Colombia sentence.
#
# It is ADVISORY, and the reason matters. Of those 218, roughly half are real
# and half are on-topic sentences that happen to be worded in isolation ("A
# minute's silence was observed throughout the country" on the Norway funeral
# card). Grounding each sentence against the source articles was tried as a
# second signal and does not separate them: the Colombia sentence scores 0.60
# grounded, because `judge`, `ruled` and `harmful` all appear SOMEWHERE across
# fourteen articles. Deciding whether a sentence belongs needs the meaning, not
# the words, so the enforcing check is L-08 in the critique pass, which reads
# the articles. This one is the deterministic tripwire that measures the rate
# for free and runs in the served-output gate, where no article text exists.
ORPHAN_MIN_STEMS = 3          # below this a sentence has too little vocabulary
ORPHAN_MIN_SENTENCES = 5      # below this "the rest of the summary" is too thin
                              # to judge against. Real cards run 8 sentences or
                              # more; over the archive this costs 13 of 218
                              # flags and still catches the Colombia sentence.


def e12_isolated_sentence(summary: str) -> list[Finding]:
    sents = sentences(summary or "")
    if len(sents) < ORPHAN_MIN_SENTENCES:
        return []
    stems = [title_word_stems(s) for s in sents]
    out: list[Finding] = []
    for i, sent in enumerate(sents):
        # The opening sentence introduces the story, so it has nothing to
        # echo yet and can never be the orphan.
        if i == 0 or len(stems[i]) < ORPHAN_MIN_STEMS:
            continue
        rest: set = set()
        for j in range(len(sents)):
            if j != i:
                rest |= stems[j]
        if not (stems[i] & rest):
            out.append(Finding(
                "E-12",
                f"sentence {i + 1} of {len(sents)} shares no word with the "
                f"rest of the summary: \"{sent[:90]}\""))
    return out


# E-10 (a location named in the headline appears in the summary) is NOT
# implemented here. A regex cannot tell a place from any other capitalised
# opener: the first draft flagged "Mudslides Kill Dozens..." as a headline
# whose location the summary omitted. Distinguishing a place from a plural
# noun needs either a gazetteer this module may not carry (stdlib only) or the
# model, so the rule lives in the critique pass as L-07 instead. Shipping a
# low-precision check would train the operator to ignore findings, which is
# how the tracking issue accumulated 26 unread comments.


# ---------------------------------------------------------------------------
# F: feed level
# ---------------------------------------------------------------------------
DUP_STEM_OVERLAP = 4


def f02_duplicate_headlines(titles: Iterable[str]) -> list[Finding]:
    titles = list(titles)
    stems = [title_word_stems(t) for t in titles]
    out: list[Finding] = []
    for i in range(len(titles)):
        for j in range(i + 1, len(titles)):
            shared = stems[i] & stems[j]
            if len(shared) >= DUP_STEM_OVERLAP:
                out.append(Finding(
                    "F-02",
                    f"duplicate story ({len(shared)} shared stems "
                    f"{sorted(shared)}): \"{titles[i][:60]}\" / \"{titles[j][:60]}\""))
    return out


def f04_count_match(header_count: int | None, rendered: int,
                    expected: int | None = None) -> list[Finding]:
    out: list[Finding] = []
    if header_count is None:
        out.append(Finding("F-04", 'no "N stories loaded" header count found'))
    elif header_count != rendered:
        out.append(Finding("F-04",
                           f"header says {header_count} stories but {rendered} cards rendered"))
    if expected is not None and rendered != expected:
        out.append(Finding("F-04",
                           f"{rendered} cards rendered but the configured feed size is {expected}"))
    return out


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
# E-13: a number in the card must exist in the source articles.
#
# On 2026-09-20 a live card headlined "Suicide Attack Kills 31 at Pakistan
# Mosque". Across its 22 source articles there were 23 mentions of 16, two of
# 21, and none of 31. The figure was invented, in a headline, about a death
# toll, and the card's own summary said "Other reports state at least 21 people
# died" a sentence later: it knew the sources disagreed and asserted a third
# number anyway.
#
# Nothing caught it. Every other rule here reads the card alone; this is the
# first that reads the card against what it was written from, which is why it
# is the one that catches a fabrication rather than a malformation.
#
# Deliberately narrow, because a false positive here blocks a true story:
#   - only integers of two digits or more, so "five officers" and years are out
#     of scope and ordinary prose numbers do not trip it;
#   - a number is grounded if it appears anywhere in any source, with or
#     without a thousands separator, so a reformatted 1,200 still matches;
#   - percentages and money keep their digits and are checked the same way.
# The headline is checked with the summary because the headline is the claim a
# reader carries away, and this one was wrong there first.
#
# Decimals (rev 85). The pattern was `\b\d[\d,]*\b`, which read "8.3%" as the
# single digits 8 and 3 and ignored both, so no decimal figure was ever
# checked: on run #385 "8.3% of passengers" and "Talarico with 47.6% ...
# Paxton's 44.7%" shipped unexamined. Numbers now keep their decimal part, and
# the extraction is grounding.numbers_in, the same function the index uses.
#
# Attachment (rev 85). Existence is not enough. The Iraq card of 2026-10-01
# said the Pentagon reported 4,419 U.S. military deaths "during the operation",
# the operation being Operation Inherent Resolve (2014 onward). The sources put
# 4,419 beside the 23 years since 2003. E-13 passed because 4,419 is in them.
# So a number is now also checked against the NAME it is attached to: when a
# card sentence puts a number beside a multi-word proper name (or "the
# operation", resolved to the name it refers back to), and no source sentence
# carrying that number holds that name, while some source sentence carrying it
# holds a DIFFERENT name that starts with the same word ("Operation ..."), the
# card has moved the number from one thing to another. That is enforced. The
# looser question, whether any source sentence carrying the number shares any
# word with the card's sentence, is E-17, advisory, because "Attack Kills 16"
# against "recovered 16 bodies" shares none and is right.
_NUM_RE = _grounding._NUM_RE


def _numbers(text: str) -> set[str]:
    return set(_grounding.numbers_in(text))


# Glued units (2026-12-07). "30km" and "$40bn" are read as 30 and 40, on the
# card and in the sources. A record written before that never indexed a source
# that wrote "30km", so against it a card's glued-only number cannot be
# confirmed absent and is not asked. Evidence without the flag (a stand-in
# object) is treated as able to answer, as for decimals.
#
# Read as written (A4, 2026-12-25): a clock time gives its hour, a day ordinal
# beside a month is the day, and a number spelled out of ten or more is read
# (grounding.numbers_in, the same function on both sides). A record written
# before that read no spelled number in its sources, so against it a card's
# spelled-only number is not asked, exactly as for glued units.
def _checkable_numbers(text: str, ev) -> set[str]:
    nums = _numbers(text)
    if not getattr(ev, "units", True):
        nums -= _grounding.glued_numbers_in(text)
    if not getattr(ev, "spelled", True):
        nums -= _grounding.written_numbers_in(text)
    return nums


_DEFINITE = re.compile(r"\bthe\s+([a-z]+)\b")


_HEAD_WORD = re.compile(r"[A-Za-z][\w'’.-]*")


def _headline_names_text(title: str, summary: str) -> str:
    """The head with Title Case capitals that mark no name taken down.

    A Title Case head capitalises every word, so a name reader sees one long
    name: run #421 (2026-11-04) read "Jakarta Following Wiretapping
    Investigation" as a name, found no source putting 20,000 beside it, and
    held the whole edition on a head whose number its sources carry beside
    Jakarta. A word keeps its capital only when the summary also capitalises
    it past a sentence's first word, or it is an acronym. A sentence-case head
    is returned as written.
    """
    words = _HEAD_WORD.findall(title or "")
    long_words = [w for w in words if len(w) >= 4]
    if not long_words or sum(w[:1].isupper() for w in long_words) / len(long_words) < 0.6:
        return title
    named = set()
    for s in sentences(summary or ""):
        for w in _HEAD_WORD.findall(s)[1:]:
            if w[:1].isupper():
                named.add(w.lower())

    def fold(m: "re.Match[str]") -> str:
        w = m.group(0)
        if w.isupper() or w.lower() in named:
            return w
        return w.lower()
    return _HEAD_WORD.sub(fold, title)


def _card_sentences(title: str, summary: str):
    """(field, sentence, names attached in it), in reading order.

    A definite noun phrase ("the operation") is resolved to the most recent
    earlier multi-word name that starts with that word ("Operation Inherent
    Resolve"), which is how the Iraq card attached its number.
    """
    seen: list[str] = []
    out = []
    parts = [("headline", title)] if title else []
    parts += [("summary", s) for s in sentences(summary or "")]
    for field, sent in parts:
        names = list(_grounding.proper_names(
            _headline_names_text(sent, summary) if field == "headline" else sent))
        for m in _DEFINITE.finditer(sent):
            word = m.group(1)
            for nm in reversed(seen):
                if nm.split(" ")[0] == word and nm not in names:
                    names.append(nm)
                    break
        out.append((field, sent, names))
        seen.extend(_grounding.proper_names(sent))
    return out


# Words a name can carry that say nothing about WHICH thing it names: "Juror
# Number 2", "No. 10", "Martin Luther King Jr", "Acme Inc". A name left with
# nothing else after its first word has nothing to test, and is never a rival.
_NAME_FILLER = frozenset({"number", "no", "jr", "sr", "inc"})
_MONTH_WORDS = frozenset("""
january february march april may june july august september october november
december jan feb mar apr jun jul aug sep sept oct nov dec
""".split())
_TOKEN_TRIM = "\"'“”‘’()[],;:.!?"


def _name_rest(name: str) -> list[str]:
    """The distinctive words of a name after its first, fillers dropped."""
    return [w for w in (_grounding.context_word(t) for t in name.split(" ")[1:])
            if w and w not in _NAME_FILLER]


def _sentence_tokens(sent: str) -> list[str]:
    return [_grounding.name_key(t.strip(_TOKEN_TRIM)) for t in (sent or "").split()]


def _positions(tokens: list[str], name: str) -> list[int]:
    """Token positions of `name` in a folded sentence (every word of it)."""
    want = name.split(" ")
    k = len(want)
    out: list[int] = []
    for i in range(len(tokens) - k + 1):
        if tokens[i:i + k] == want:
            out.extend(range(i, i + k))
    return out


def _date_day(tokens: list[str], i: int) -> bool:
    """The number at `i` is a day of the month ("December 27", "27 December")."""
    return ((i > 0 and tokens[i - 1] in _MONTH_WORDS)
            or (i + 1 < len(tokens) and tokens[i + 1] in _MONTH_WORDS))


def _nearest_names(sent: str, n: str, names: list[str]) -> set[str]:
    """The card's names nearest the number `n`, within six words of it.

    A literal name is placed where it is written; a name a definite noun
    phrase resolved to ("the operation") is placed where "the <word>" is. A
    number that is a day of the month counts nothing beside a name and has
    no nearest name: "Al Nassr play on December 27" dates the match.
    """
    toks = _sentence_tokens(sent)
    num_at = [i for i, t in enumerate((sent or "").split())
              if n in _grounding.numbers_in(t)]
    num_at = [i for i in num_at if not _date_day(toks, i)]
    if not num_at:
        return set()
    dist: dict[str, int] = {}
    for nm in names:
        pos = _positions(toks, nm)
        if not pos:
            first = nm.split(" ")[0]
            pos = [i for i in range(1, len(toks))
                   if toks[i] == first and toks[i - 1] == "the"]
        if pos:
            dist[nm] = min(abs(p - q) for p in pos for q in num_at)
    if not dist:
        return set()
    best = min(dist.values())
    if best > _grounding.CONTEXT_WINDOW:
        return set()
    return {nm for nm, d in dist.items() if d == best}


def _misattached(ev, n: str, names: list[str], sent: str | None = None, *,
                 report: bool = False) -> str | None:
    """The card's name the sources do not put beside `n`, when they put a rival.

    TWO FORMS, by what the evidence can see (A3, 2026-12-25). Over 26 editions
    the index form below cut 69 lines at the final check, and every one a
    reviewer could read against the publisher's page was TRUE: a name the
    source spells another way ("U.S. Senate", "Juror #2", "Jones, 55") read as
    a rival, a list of four people each with a number, a date beside a club.
    The index holds exact name strings, a six-word window and a 2% Bloom rate,
    so it cannot tell a variant from a rival.

    Against a committed index (a Verifier: the final check, F-1, the card
    gate, a cached card in Stage 2) the answer is "cannot confirm". Nothing
    is returned unless `report` asks for it, and a reported finding is
    classed "cannot confirm" by `rigor.audit_text`: never cut, never a hold.

    Against the text in memory (Stage 2, `grounding.TextIndex`), the STRONG
    form, read from the source sentences and not from Bloom pairs, and all
    four must hold:
      1. the name is the card's nearest name to the number, within six words,
         or the name "the operation" resolves to (a day of the month has none);
      2. a source sentence carrying the number holds a different name with the
         same first word and no other word in common;
      3. no source sentence carrying the number holds any other word of the
         card's name;
      4. the name has a distinctive word left after its first, once "number",
         "no", "jr", "sr" and "inc" are dropped.
    That is the Iraq card: "4,419 ... during Operation Inherent Resolve"
    against sources that put 4,419 beside Operation Iraqi Freedom alone.
    """
    if not getattr(ev, "contexts", False):
        return None
    held = getattr(ev, "num_sentences", None)
    if held is not None:
        near = _nearest_names(sent or "", n, names) if sent else set(names)
        carrying = [(nm, ws) for nums, nm, ws in held if n in nums]
        if not carrying:
            return None
        for nm in names:
            if nm not in near:
                continue
            first = nm.split(" ")[0]
            rest = set(_name_rest(nm))
            if not rest:
                continue
            if any(rest & ws for _nms, ws in carrying):
                continue
            if any(nm in nms for nms, _ws in carrying):
                continue
            rival = any(r != nm and r.split(" ")[0] == first
                        and not (set(_name_rest(r)) & rest)
                        for nms, _ws in carrying for r in nms)
            if rival:
                return nm
        return None
    if not report:
        return None
    for nm in names:
        if ev.has_pair(n, "P:" + nm):
            continue
        if not ev.has_pair(n, "F:" + nm.split(" ")[0]):
            continue
        # Every distinctive word of the name beside the number in some source
        # sentence means the name is there in another form ("Donald Trump"
        # for "President Donald Trump"): not a rival. A name with no
        # distinctive word left has nothing to test and is not one either.
        rest = _name_rest(nm)
        if not rest or all(ev.has_pair(n, w) for w in rest):
            continue
        return nm
    return None


def _appositive_confirmed(ev, n: str, sent: str) -> bool:
    """`Name, n,` sets n beside Name alone, and a source sentence does too.

    "Kulbergs, 47, of the centrist United List party" gives the age to
    Kulbergs. The rival test reads every name in the sentence as a candidate
    for what 47 counts, so a source that phrased the party differently and
    mentioned another "United ..." beside 47 failed a correct card (served
    2026-10-03, verify-production red). When the number is an appositive and
    every distinctive word of its head name pairs with it in some source
    sentence, the attachment is confirmed and the other names are not rivals.
    The Iraq shape ("4,419 U.S. military deaths during the operation") is not
    an appositive and is still judged by `_misattached`.
    """
    if not getattr(ev, "contexts", False):
        return False
    m = re.search(r"((?:[A-Z][\w'’.-]*\s+){0,3}[A-Z][\w'’.-]*),\s*" + re.escape(n) + r"\s*,", sent)
    if not m:
        return False
    words = [w for w in (_grounding.context_word(t) for t in m.group(1).split()) if w]
    return bool(words) and all(ev.has_pair(n, w) for w in words)


def _name_key_bare(name: str) -> str:
    """A name folded as `grounding.name_key`, with a leading article dropped."""
    return re.sub(r"^(?:the|a|an)\s+", "", _grounding.name_key(name))


def e13_numbers_are_sourced(title: str, summary: str, sources,
                            ignore_names: Iterable[str] = (),
                            report_unconfirmable: bool = False) -> list[Finding]:
    """Every number in the card appears in its sources, beside what it counts.

    `ignore_names` are names the attachment half must not read as what a
    number counts: the outlets a divergence point attributes a figure to
    ("The Daily Beast and The Hill emphasize ... 2028"). An article rarely
    names its own masthead beside a figure, so an outlet name is never found
    beside the number in a source, and a rival "Daily ..." name elsewhere
    would read as a misattachment.

    `report_unconfirmable` adds the misattachments a committed index can
    only suspect (see `_misattached`); `rigor.audit_text` asks for them and
    classes them "cannot confirm". Every enforcing caller leaves it off.
    """
    ignore = {_name_key_bare(n) for n in ignore_names or () if n}
    ev = _evidence(sources)
    findings: list[Finding] = []
    decimals = getattr(ev, "decimals", True)
    for field, text in (("headline", title), ("summary", summary)):
        for n in sorted((n for n in _checkable_numbers(text, ev)
                         if not ev.has_number(n)),
                        key=lambda x: float(x)):
            if "." in n and not decimals:
                continue  # a format-2 index never recorded decimals
            findings.append(Finding(
                "E-13",
                f"{field} states {n}, which appears in none of the source articles: "
                f"source it or cut it",
            ))
    findings.extend(e13_units_convert(title, summary))
    for field, sent, names in _card_sentences(title, summary):
        for n in sorted(_checkable_numbers(sent, ev)):
            if not ev.has_number(n):
                continue
            if _appositive_confirmed(ev, n, sent):
                continue
            rival = _misattached(ev, n, [nm for nm in names
                                         if _name_key_bare(nm) not in ignore],
                                 sent, report=report_unconfirmable)
            if rival:
                findings.append(Finding(
                    "E-13",
                    f"{field} puts {n} beside \"{rival}\", but no source sentence "
                    f"carrying {n} names it and one names another "
                    f"\"{rival.split(' ')[0]} ...\": \"{sent[:90]}\""))
    return findings


# ---------------------------------------------------------------------------
# Unit conversion (A1, 2026-12-25). The FP-7 card said the missile could "hit
# targets within 250km, or up to 186 miles", which reads as one distance in
# two units; 250 km is 155 miles, and 186 miles was a second figure from a
# photo caption. Two measures of one quantity joined by "or", "about" or a
# parenthesis must convert, within 3% or the second figure's own rounding
# (see _uc_close), or the second figure is cut (derived_grounding.repair_card). Emitted as an
# E-13 finding: a number that does not mean what the sentence says it means.
# ---------------------------------------------------------------------------
_UC_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_UC_UNITS = {
    "km": ("length", 1.0), "kms": ("length", 1.0), "kilometer": ("length", 1.0),
    "kilometers": ("length", 1.0), "kilometre": ("length", 1.0),
    "kilometres": ("length", 1.0),
    "mi": ("length", 1.609344), "mile": ("length", 1.609344),
    "miles": ("length", 1.609344),
    "kg": ("mass", 1.0), "kilogram": ("mass", 1.0), "kilograms": ("mass", 1.0),
    "kilo": ("mass", 1.0), "kilos": ("mass", 1.0),
    "lb": ("mass", 0.45359237), "lbs": ("mass", 0.45359237),
    "pound": ("mass", 0.45359237), "pounds": ("mass", 0.45359237),
    "c": ("temp", "c"), "°c": ("temp", "c"), "celsius": ("temp", "c"),
    "degrees celsius": ("temp", "c"),
    "f": ("temp", "f"), "°f": ("temp", "f"), "fahrenheit": ("temp", "f"),
    "degrees fahrenheit": ("temp", "f"),
}
_UC_UNIT = (r"(degrees\s+(?:celsius|fahrenheit)|kilomet(?:er|re)s?|kms?|miles?|mi|"
            r"kilograms?|kilos?|kg|lbs?|pounds?|°\s?[cf]|celsius|fahrenheit|[cf])")
_UC_JOIN = (r"\s*(?:,\s*)?(?:\(\s*|(?:or|about)\s+)"
            r"(?:(?:or|about|up\s+to|roughly|nearly|around|some|approximately|almost|"
            r"more\s+than|over|under)\s+)*")
_UC_RE = re.compile(r"(?<![\w.])" + _UC_NUM + r"\s?" + _UC_UNIT + r"\b" + _UC_JOIN
                    + _UC_NUM + r"\s?" + _UC_UNIT + r"\b", re.I)


def _uc_unit(u: str):
    return _UC_UNITS.get(re.sub(r"\s+", " ", u.lower().replace("° ", "°")))


def _uc_close(want: float, got_raw: str) -> bool:
    """`got_raw` is `want` within 3%, or within its last written digit
    ("15 km (9 miles)": 9.3 written as 9), or a round figure (a whole
    multiple of ten) within 10%. The last is measured: over the 4,025
    archived cards (2026-12-25) the only other pairs a 3% rule caught were
    round conversions a writer chose ("15 kilometers (10 miles)", "150
    kilometers (90 miles)"); the FP-7 card's 186 for 155 is 20% out."""
    got = float(got_raw.replace(",", ""))
    digits = got_raw.replace(",", "").split(".")
    step = 10 ** -len(digits[1]) if len(digits) == 2 else 1
    if abs(got - want) <= max(0.03 * abs(want), step / 2.0 + 1e-9):
        return True
    return len(digits) == 1 and got >= 10 and got % 10 == 0 \
        and abs(got - want) <= 0.10 * abs(want)


def _uc_convert(x: float, a, b) -> float | None:
    if a[0] != b[0] or a[1] == b[1]:
        return None
    if a[0] == "temp":
        return x * 9 / 5 + 32 if a[1] == "c" else (x - 32) * 5 / 9
    return x * a[1] / b[1]


def unit_conversion_problems(text: str) -> list[tuple[str, str]]:
    """(the joined span, the second figure's span) for each pair that does not convert."""
    out = []
    for m in _UC_RE.finditer(text or ""):
        a, b = _uc_unit(m.group(2)), _uc_unit(m.group(4))
        if not a or not b:
            continue
        x = float(m.group(1).replace(",", ""))
        want = _uc_convert(x, a, b)
        if want is None:
            continue
        back = _uc_convert(float(m.group(3).replace(",", "")), b, a)
        if _uc_close(want, m.group(3)) or (back is not None and _uc_close(back, m.group(1))):
            continue
        out.append((m.group(0), text[m.end(2):m.end(0)]))
    return out


def e13_units_convert(title: str, summary: str) -> list[Finding]:
    out = []
    for field, text in (("headline", title), ("summary", summary)):
        for span, _second in unit_conversion_problems(text):
            out.append(Finding(
                "E-13", f"{field} joins two measures that do not convert as one: "
                        f"\"{span[:80]}\""))
    return out


# ---------------------------------------------------------------------------
# E-16 on points (A1, 2026-12-25; 12-20 plan A2). A point that calls its own
# subject separate, unrelated or unlinked is describing a member about another
# story: "The Times of India featured a separate military test involving
# India's Agni-Prime ballistic missile". Reported speech is the story's own
# claim ("police said the fire was not linked to the protest") and is kept.
# "Omitted by" the coverage is NOT read: "X gave the seismic readings, which
# other outlets omitted" is the commonest true divergence point there is
# (measured over the 4,025 archived rows, 2026-12-25), so it cannot tell a
# member about another story from a detail one outlet carried.
# ---------------------------------------------------------------------------
_POINT_OFF_STORY = re.compile(
    r"\b(?:a|an|in\s+a)\s+separate\s+(?:[\w-]+\s+){0,2}?"
    r"(?:test|report|story|event|incident|development|matter|case|"
    r"announcement|launch|operation|campaign)s?\b"
    r"|\b(?:unrelated|unlinked|unconnected)\s+(?:to|with)\b"
    r"|\bnot\s+(?:linked|related|connected)\s+(?:to|with)\b", re.I)
_POINT_REPORTED = re.compile(
    r"\b(?:said|says|say|stated|states|told|according to|announced|claimed|claims|"
    r"insisted|denied|confirmed that|argu\w*|alleg\w*)\b", re.I)


def e16_point_off_story(point: str) -> list[Finding]:
    text = (point or "").strip()
    m = _POINT_OFF_STORY.search(text)
    if not m or _POINT_REPORTED.search(text):
        return []
    return [Finding("E-16", f'point calls its own subject "{m.group(0).strip()}", '
                            f'another story: "{text[:90]}"')]


# ---------------------------------------------------------------------------
# A false consensus (A1, 2026-12-25; 12-20 plan gate 2). "All sources report
# ... nearly seven billion dollars for Israel" while ten outlets' headlines
# said $6 billion. A consensus point that opens on a universal and carries a
# figure with a scale word fails when two or more member headlines carry a
# different figure on that scale word. The point is cut (Stage 2 8d.3).
# ---------------------------------------------------------------------------
_UNIVERSAL = re.compile(
    r"^\W*(?:all|every)\s+(?:of\s+the\s+)?(?:sources?|outlets?|reports?|members?|"
    r"articles?|coverage|accounts?)\b", re.I)
_SCALE_OF = {1e3: "thousand", 1e6: "million", 1e9: "billion", 1e12: "trillion"}


def _scaled_figures(text: str) -> list[tuple[str, float]]:
    """(scale word, value in that scale) for each figure written with a scale."""
    from pipeline.editorial import derived_grounding as dg  # noqa: late, a cycle
    out = []
    for v in dg.digit_values(text) + dg.spoken_values(text):
        t = v.text.lower()
        for size, word in sorted(_SCALE_OF.items(), reverse=True):
            if word in t or re.search(r"\d(?:" + {"thousand": "k", "million": "mn?|mln",
                                                  "billion": "bn?|bln",
                                                  "trillion": "tn|trn"}[word] + r")\b", t):
                out.append((word, v.value / size))
                break
    return out


def consensus_overclaim(point, headlines: Iterable[str]) -> list[Finding]:
    text = point_text(point).strip()
    if not _UNIVERSAL.match(text):
        return []
    claimed = _scaled_figures(text)
    if not claimed:
        return []
    out = []
    for word, val in claimed:
        other = []
        for h in headlines or ():
            figs = [v for w, v in _scaled_figures(h or "") if w == word]
            if figs and all(abs(v - val) > 0.05 * max(abs(val), 1e-9) for v in figs):
                other.append(h)
        if len(other) >= 2:
            out.append(Finding(
                "E-13", f"point says every source gives {val:g} {word}, and "
                        f"{len(other)} member headlines give another figure: "
                        f"\"{text[:80]}\""))
    return out


def e17_numbers_are_attached(title: str, summary: str, sources) -> list[Finding]:
    """A sourced number shares at least one word with a source sentence carrying it."""
    ev = _evidence(sources)
    if not getattr(ev, "contexts", False):
        return []
    out: list[Finding] = []
    for field, sent, _names in _card_sentences(title, summary):
        words = {w for w in _grounding.context_words(sent)}
        if not words:
            continue
        # A spelled number has no context pairs in the index (they are read
        # per digit token), so this advisory question is not asked of one.
        for n in sorted(_checkable_numbers(sent, ev) - _grounding.written_numbers_in(sent)):
            if not ev.has_number(n):
                continue
            if not any(ev.has_pair(n, w) for w in words):
                out.append(Finding(
                    "E-17",
                    f"{field} states {n}, but no source sentence carrying {n} "
                    f"shares a word with this one: \"{sent[:90]}\""))
    return out


# E-14: a quotation in the card must be verbatim in the source articles.
#
# L-02 has always said "every quotation is verbatim, pronouns included", but it
# lived in the critique pass, which is an LLM judging an LLM and is capped at
# 20 flash requests a day. A quotation is the one thing a reader is entitled to
# treat as literal, so it is worth a deterministic check at write time. This is
# the second grounded rule, and it reads the same source text E-13 does.
#
# Narrow, because scare quotes and single words are not quotations:
#   - only spans of four words or more, so "reform", "special operation" and
#     quoted titles are out of scope;
#   - matching ignores case, whitespace and the difference between a curly and
#     a straight apostrophe, all of which the summarizer changes freely;
#   - an elided quote is checked segment by segment around the ellipsis, since
#     the sources never contain the ellipsis itself.
# Anything that survives all of that and still does not appear is a line the
# card puts in someone's mouth that they did not say.
_QUOTE_RE = re.compile(r"[\u201c\"]([^\u201c\u201d\"]{8,400})[\u201d\"]")
_ELLIPSIS_RE = re.compile(r"\.\.\.|\u2026")


def _fold_quote(text: str) -> str:
    """Lowercase, straighten the punctuation the summarizer rewrites, collapse."""
    t = (text or "").lower()
    for curly, plain in (("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'),
                         ("\u201d", '"'), ("\u2013", "-"), ("\u2014", "-")):
        t = t.replace(curly, plain)
    return re.sub(r"\s+", " ", t).strip()


def e14_quotes_are_verbatim(title: str, summary: str, sources) -> list[Finding]:
    """Every quotation of four words or more appears verbatim in the sources.

    Verbatim includes the punctuation between the words (rev 85). The Hegseth
    card of 2026-10-01 turned a source's "...the 'woke department'... no longer
    work here" into "...the 'woke department'. No longer work here," which
    reads as two sentences the speaker never said in that order. The word
    shingles strip punctuation, so it passed. Each junction inside a quoted
    segment that CARRIES a mark (.,;:!? or an ellipsis) must now appear with
    that mark in a source. An ellipsis in the card is the one legitimate cut
    mark: the quotation is split there and each side is checked on its own.
    A segment's closing mark is typography and is not examined.
    """
    ev = _evidence(sources)
    findings: list[Finding] = []
    for field, text in (("headline", title), ("summary", summary)):
        for raw in _QUOTE_RE.findall(text or ""):
            if len(raw.split()) < 4:
                continue
            segments = [seg for seg in _ELLIPSIS_RE.split(raw) if len(seg.split()) >= 3]
            if not segments:
                segments = [raw]
            missing = [seg for seg in segments if not ev.has_span(seg)]
            if missing:
                shown = _fold_quote(missing[0])[:70]
                findings.append(Finding(
                    "E-14",
                    f"{field} quotes \"{shown}\", which appears in none of the "
                    f"source articles: quote it as written or paraphrase it",
                ))
                continue
            if not getattr(ev, "punctuation", False):
                continue
            for seg in segments:
                bad = next(((w, mark, nxt) for _j, mark, w, nxt
                            in _grounding.quote_junctions(seg)
                            if mark and not ev.has_junction(f"{w}{mark}{nxt}")),
                           None)
                if bad:
                    w, mark, nxt = bad
                    findings.append(Finding(
                        "E-14",
                        f"{field} quotes \"{_fold_quote(seg)[:70]}\" with "
                        f"\"{w}{mark} {nxt}\", punctuation no source carries "
                        f"there: restore the source's punctuation (an ellipsis "
                        f"marks a cut) or paraphrase it",
                    ))
                    break
    return findings


# ---------------------------------------------------------------------------
# E-16: a sentence that changes the subject.
#
# On 2026-10-01 the Putin card ran "Separately, two sold-out concerts by Kanye
# West in St. Petersburg ... were officially canceled", and the pensions card
# ended "Separately, an incident at an RAF base was reported ...". The cluster
# had let in unrelated stories and the summarizer, writing faithfully from what
# it was handed, joined them with a topic-shift adverb. A card describes one
# event (L-03); a sentence that opens by announcing it is about something else
# is the card saying so itself. Enforced, and the write-time repair cuts it
# (with the sentences that follow it until one returns to the story's names).
# ---------------------------------------------------------------------------
TOPIC_SHIFT_RE = re.compile(
    r"^\W*(?:separately|in other news|in an unrelated|in unrelated news|"
    r"in a separate (?:development|incident|story|case)|elsewhere|"
    r"meanwhile,?\s+in|on another (?:front|note)|in other developments)\b",
    re.I)


def e16_topic_shift(summary: str) -> list[Finding]:
    out: list[Finding] = []
    for para in re.split(r"\n\s*\n", summary or ""):
        for sent in sentences(para):
            m = TOPIC_SHIFT_RE.match(sent)
            if m:
                out.append(Finding(
                    "E-16",
                    f'sentence opens on "{m.group(0).strip()}", announcing another '
                    f'story: "{sent[:90]}"'))
    return out


# ---------------------------------------------------------------------------
# E-20: the lede points back at a sentence that is not there.
#
# A cut removes a sentence and keeps the rest, and the sentence most often
# cut is the first, because it carries the numbers. On 2026-12-16 four of the
# twenty opened mid-thought: "The security push follows the death of..."
# under "Hochul Announces New Subway Safety Investments", "The incident
# follows statements from..." under an Iran tanker strike, and an export cut
# left "However, the broadcaster..." as a lede; on 12-15 "This legal
# limitation directly governs 382 of the 548 condemned inmates." On Air read
# them aloud. A reader who meets "the incident" first has no incident.
#
# Fires when sentence 1 opens on a connective ("However", "Meanwhile") or a
# pronoun or demonstrative ("It", "This", "His"; "This week" is a time, not a
# referent), or on "The" plus a lowercase noun phrase none of whose stems is
# in the headline. Not on "The X of ..." or "The X in ..." (the phrase names
# its own referent: "The board of trustees of the World Economic Forum
# voted"), on a capitalised appositive ("The medical humanitarian
# organization Doctors Without Borders"), nor on a lede that opens on a
# quotation (a pronoun inside quotes is the speaker's). "The pact covers"
# under "Sign Free Trade Pact" is clean: the headline introduces the pact.
#
# ADVISORY, and it must stay a repair trigger, never a hold: a definite noun
# phrase can refer back to the headline by a synonym ("The blast" under
# "Detonation"), which no stem list can see. 30 days of printed cards
# (2026-11-16..12-16, 620 in the twenty): see docs/EDITORIAL-STANDARD.md.
# The repair is `derived_grounding.repair_lede`, which prepends consensus
# point 1 when that point shares two headline stems and changes nothing
# otherwise.
# ---------------------------------------------------------------------------
LEDE_CONNECTIVE_RE = re.compile(
    r"^(?:However|But|Also|Meanwhile|Additionally|Furthermore|Moreover|"
    r"In addition|Instead|Still|Yet|Nevertheless|Nonetheless|Likewise|"
    r"Similarly|Consequently|Therefore|Thus)\b")
LEDE_PRONOUN_RE = re.compile(
    r"^(He|She|It|They|Another|These|Those|This|That|Both|Such|His|Her|"
    r"Their|Its|Them)\b(?:\s+([a-z]+))?")
_LEDE_TIME = frozenset(
    "week weekend year month morning afternoon evening night day time summer "
    "winter spring autumn fall season quarter decade century".split())
# A preposition after the noun phrase names what it is: "The X of ...".
_LEDE_PREP = frozenset(
    "of from in on at for against over between by with into near to among "
    "across after before during under about".split())
# Words that end the noun phrase: the verb is not part of what is named.
_LEDE_VERBS = frozenset(
    "follows follow came comes covers cover was is were are has have had will "
    "would could can may might occurred began begins took takes marks marked "
    "remains remain also said says faces arose represents represent".split())
_LEDE_TOKEN = re.compile(r"[A-Za-z0-9][\w'’.-]*|,")


def _lede_stems(words) -> set:
    out: set = set()
    for w in words:
        for part in re.split(r"-", w.lower().replace("’", "'")):
            part = _POSSESSIVE.sub("", part)
            if len(part) >= 2:
                out.add(_stem(part))
    return out


def _stems_meet(a: set, b: set) -> bool:
    """Shared stem, or one stem inside the other ("design" in "redesign")."""
    if a & b:
        return True
    return any(len(x) >= 5 and len(y) >= 5 and (x in y or y in x)
               for x in a for y in b)


def orphan_lede(title: str, summary: str) -> str | None:
    """Why sentence 1 points back at nothing, or None. E-20's core."""
    sents = sentences(summary or "")
    if not sents:
        return None
    s = sents[0].lstrip()
    if not s or s[0] in "\"'“‘(":
        return None
    m = LEDE_CONNECTIVE_RE.match(s)
    if m:
        return f'opens on the connective "{m.group(0)}"'
    m = LEDE_PRONOUN_RE.match(s)
    if m:
        nxt = m.group(2) or ""
        if m.group(1) in ("This", "That", "These", "Those") and nxt in _LEDE_TIME:
            return None
        return f'opens on "{m.group(1)}", which refers to nothing before it'
    if not s.startswith("The "):
        return None
    toks = _LEDE_TOKEN.findall(s[4:])
    np: list[str] = []
    i = 0
    while i < len(toks) and len(np) < 2:
        t = toks[i]
        if t == "," or not t[0].islower():
            break
        if t in _LEDE_PREP:
            if not np or t == "of" or len(np) < 2:
                return None
            break
        if np and (t in _LEDE_VERBS or t.endswith(("ed", "ly"))):
            break
        np.append(t)
        i += 1
    if not np:
        return None
    # A capitalised appositive within the next few words names the referent
    # ("The medical humanitarian organization Doctors Without Borders").
    for t in toks[i:i + 3]:
        if t == ",":
            continue
        if t[0].isupper():
            return None
        if t in _LEDE_VERBS or t in _LEDE_PREP or t.endswith("ed"):
            break
    head = _lede_stems(w for w in re.findall(r"[A-Za-z0-9][\w'\u2019-]*", title or "")
                       if w.lower() not in TITLE_STOPWORDS)
    if _stems_meet(_lede_stems(np), head | title_word_stems(title)):
        return None
    return f'opens on "The {" ".join(np)}", which the headline never names'


def e20_orphan_lede(title: str, summary: str) -> list[Finding]:
    why = orphan_lede(title, summary)
    if not why:
        return []
    first = sentences(summary)[0]
    return [Finding("E-20", f'sentence 1 {why}: "{first[:90]}"')]


# ---------------------------------------------------------------------------
# E-19: an ordinal in the headline that no source carries.
#
# E-13 reads digits only, by design, so "Trump Hosts Third Meme Coin Gala"
# (2026-11-24) passed with no source check at all: the summary never said
# third, and the index did not record words. Headline only, second to tenth,
# and ADVISORY until a run of real editions shows how often it fires; "second"
# is also a noun and a verb. A record without ordinals (every one written
# before 2026-11-25) cannot confirm, so the rule is silent on it.
def e19_ordinals_are_sourced(title: str, summary: str, sources) -> list[Finding]:
    ev = _evidence(sources)
    have = getattr(ev, "ordinals", None)
    if have is None:
        return []
    out: list[Finding] = []
    for n in _grounding.ordinals_in(title):
        if n not in have:
            word = next((w for w, d in _grounding._ORDINAL_WORDS.items() if d == n), n)
            out.append(Finding(
                "E-19",
                f'headline states "{word}" ({n}), which no source article carries '
                f'as an ordinal: "{title[:90]}"'))
    return out


# E-18: a count that goes stale.
#
# CLAUDE.md Rule 1: a number that changes with time is a future error. "There
# are currently 841 active-duty generals and admirals" (Hegseth card,
# 2026-10-01) is wrong the day a general retires, and the card is a permanent
# /story/ page. Advisory: the fix is a dated formulation ("as of September
# 30"), which needs the date the source carried.
# ---------------------------------------------------------------------------
STALE_COUNT_RE = re.compile(
    r"\b(?:there\s+(?:are|is)\s+(?:currently|now)|(?:is|are)\s+currently|"
    r"currently\s+(?:has|have|holds?|employs?|numbers?|stands?\s+at|totals?)|"
    r"(?:now|currently)\s+(?:numbers?|totals?|stands?\s+at))\s+"
    r"(?:about\s+|around\s+|roughly\s+|some\s+|more\s+than\s+|over\s+|nearly\s+|"
    r"almost\s+)?\d", re.I)


def e18_stale_count(summary: str) -> list[Finding]:
    return [Finding("E-18",
                    f'a count stated as "{m.group(0).strip()}" goes stale; date it '
                    f'or drop the time word: "{_ctx(summary, m.group(0))}"')
            for m in STALE_COUNT_RE.finditer(summary or "")]


# ---------------------------------------------------------------------------
# What the grounded rules read
# ---------------------------------------------------------------------------
# E-13 and E-14 need two answers about the source articles and nothing else:
# is this number in them, is this span of words in them. They used to take the
# articles' text and answer both by substring, which worked only while the text
# was to hand.
#
# It cannot be kept to hand. `articles.full_text` lives in the gitignored state
# database and dies with the Actions cache, and the permanent record that used
# to hold it, `frontend/build-data/grounding/`, is committed to a public repo,
# which put 519,041 characters of publisher prose in its history against the
# top-priority control in `docs/IP-COMPLIANCE.md`. So the after-the-fact
# evidence is now a verification index (`editorial/grounding.Verifier`): the
# set of numbers, and a Bloom filter of word shingles that answers membership
# and cannot be read back as journalism.
#
# Both backings are accepted here, behind one interface, so E-13 and E-14 stay
# ONE implementation. Two rules, one at write time over text and one at audit
# time over an index, would be two rules that drift.
# The write-time backing is grounding.TextIndex, built with the same
# extraction as the persisted record, so the two cannot drift.
_TextEvidence = _grounding.TextIndex


def _evidence(sources):
    """`sources` as something that answers the two grounded questions.

    A str is the write-time case. Anything already carrying `has_number` is a
    Verifier, or a stand-in for one, and is used as given.
    """
    if hasattr(sources, "has_number"):
        return sources
    return _TextEvidence(sources or "")


class Validator(NamedTuple):
    id: str
    name: str
    status: str
    fn: Callable
    scope: str  # "summary", "text", "title+summary", "href", "feed"


VALIDATORS: list[Validator] = [
    Validator("S-01", "card links to /story/<uuid>/", ENFORCED, s01_href_shape, "href"),
    Validator("S-02", "summary min length", ENFORCED, s02_summary_length, "summary"),
    Validator("S-03", "summary ends in terminal punctuation", ENFORCED, s03_terminal_punctuation, "summary"),
    Validator("S-04", "quotes are balanced", ENFORCED, s04_quote_balance, "summary"),
    Validator("S-05", "no doubled word", ENFORCED, s05_doubled_words, "text"),
    Validator("S-06", "no broken abbreviation or decimal spacing", ENFORCED, s06_abbrev_spacing, "text"),
    Validator("S-07", "indefinite article agrees with the following sound", ENFORCED, s07_article_agreement, "text"),
    Validator("E-03", "no first-person pronoun outside quotes", ENFORCED, e03_first_person_outside_quotes, "summary"),
    Validator("E-04", "no orphan subordinate clause", ENFORCED, e04_orphan_subordinate, "summary"),
    Validator("E-05", "reputational claims carry attribution", ENFORCED, e05_reputational_attribution, "summary"),
    Validator("E-07", "no contested terminology in Void's voice", ADVISORY, e07_contested_terminology, "summary"),
    Validator("E-08", "no unattributed passive evaluation", ADVISORY, e08_passive_evaluation, "summary"),
    Validator("E-09", "not mostly absence of information", ADVISORY, e09_absence_of_information, "summary"),
    Validator("E-11", "no second-person pronoun outside quotes", ADVISORY, e11_second_person_outside_quotes, "summary"),
    Validator("E-12", "no sentence isolated from the rest of the summary", ADVISORY, e12_isolated_sentence, "summary"),
    Validator("E-13", "every number in the card appears in its sources", ENFORCED, e13_numbers_are_sourced, "grounded"),
    Validator("E-14", "every quotation in the card is verbatim in its sources", ENFORCED, e14_quotes_are_verbatim, "grounded"),
    Validator("E-15", "a hedge is not an attribution", ADVISORY, e15_hedge_is_not_attribution, "summary"),
    Validator("E-16", "no sentence opens by changing the subject", ENFORCED, e16_topic_shift, "summary"),
    Validator("E-17", "a sourced number shares a word with a source sentence carrying it", ADVISORY, e17_numbers_are_attached, "grounded"),
    Validator("E-18", "no count that goes stale", ADVISORY, e18_stale_count, "summary"),
    Validator("E-19", "an ordinal in the headline appears in its sources", ADVISORY, e19_ordinals_are_sourced, "grounded"),
    Validator("E-20", "the first sentence does not point back at a sentence that is not there", ADVISORY, e20_orphan_lede, "title+summary"),
]

VALIDATORS_BY_ID = {v.id: v for v in VALIDATORS}

# Declared, implemented in the Block 2 critique pass (see the standard doc).
LLM_RULES = {
    # GROUNDED: judged against the source articles.
    # Also enforced deterministically at write time by E-14, which catches the
    # invented quotation; the critique pass still judges pronouns and tense.
    "L-02": "every quotation is verbatim, pronouns included",
    "L-05": "no internal contradiction; ages, titles and numbers are sourced",
    "L-06": "criticism of a named living person carries their response",
    "L-08": "every sentence belongs to this story, judged against the articles",
    # EDITORIAL: judged from the card alone. Requiring article corroboration
    # for these silences them, which is how a grooming-advice roundup shipped
    # at rank 17 on the 2026-09-09 feed. See _CRITIQUE_EDITORIAL in
    # summarizer/cluster_summarizer.py, which holds the text the model reads.
    "L-01": "the first sentence states the event, not a reaction",
    "L-03": "the card describes one event",
    "L-04": "the card is news, not a roundup, lifestyle piece, product advice, "
            "opinion, satire or commerce",
    "L-07": "a location named in the headline is not contradicted by the summary",
}


def validate_candidate(candidate: dict, include_advisory: bool = True) -> list[Finding]:
    """Every per-card rule, against one candidate.

    Keys read: title, summary, href (optional). A missing key is skipped, so
    the pipeline can call this before a permalink exists.
    """
    title = candidate.get("title") or ""
    summary = candidate.get("summary") or ""
    href = candidate.get("href")
    # The evidence the card was written from: either the source text, under
    # `source_text`, or a `grounding.Verifier` over the persisted index, under
    # `source_index`. Absent when the caller has neither, in which case the
    # grounded rules skip rather than fail: a rule that cannot see the evidence
    # must not claim the card is wrong.
    raw_sources = candidate.get("source_index") or candidate.get("source_text")
    # A Verifier object is truthy even when it holds no record, so presence is
    # asked of the evidence rather than inferred from the key being set. An
    # empty index would otherwise read as "this number is in no source" and
    # accuse every card in the feed.
    sources = _evidence(raw_sources) if raw_sources else None
    out: list[Finding] = []
    for v in VALIDATORS:
        if v.status == ADVISORY and not include_advisory:
            continue
        if v.scope == "href":
            if href is not None:
                out.extend(v.fn(href))
        elif v.scope == "summary":
            out.extend(v.fn(summary))
        elif v.scope == "title+summary":
            out.extend(v.fn(title, summary))
        elif v.scope == "text":
            out.extend(v.fn(f"{title} {summary}"))
        elif v.scope == "grounded":
            if sources is not None and sources.present:
                out.extend(v.fn(title, summary, sources))
    return out


# ---------------------------------------------------------------------------
# Consensus and divergence points (rev 86, factual rigor plan gap 1).
#
# A card's consensus and divergence points are published on the Deep Dive and
# handed to the TL;DR, On Air and the Weekly as evidence
# (`derived_grounding.cluster_text`), and until rev 86 no rule read them. A
# point is a claim like any sentence of the summary, so it takes the same three
# rules the cut repair enforces on the summary: E-13 (a number no source
# carries, or one moved onto another name), E-14 (a quotation no source says or
# punctuates) and E-16 (a point that opens on another story). A failing point
# is DROPPED and the card survives: a point is one sentence, and the card does
# not depend on it.
#
# E-16 reads the point alone and always runs. E-13 and E-14 run only against
# evidence that is present, exactly as on the card: with none, a point is
# "cannot confirm", never "invented".
# ---------------------------------------------------------------------------
POINT_RULE_IDS = ("E-13", "E-14", "E-16")
POINT_FIELDS = ("consensus_points", "divergence_points")


def as_points(value) -> list:
    """A points field as a list. The column holds a list; tolerate a lone str."""
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def point_text(point) -> str:
    """The prose of one point. A point is a str; a dict carries it under text."""
    if isinstance(point, dict):
        return str(point.get("text") or point.get("point") or "")
    return str(point or "")


def validate_point(point, sources=None, outlets: Iterable[str] = ()) -> list[Finding]:
    """E-13, E-14 and E-16 on one consensus or divergence point.

    `sources` is what the card is checked against: the text it was written
    from, or a `grounding.Verifier`. None, or evidence that is not present,
    runs E-16 only. `outlets` are the cluster's outlet names, which a point
    attributes figures to and E-13's attachment half must not read as what
    a number counts.
    """
    text = point_text(point).strip()
    if not text:
        return []
    out = [Finding(f.id, "point: " + f.message)
           for f in e16_topic_shift(text) + e16_point_off_story(text)]
    ev = _evidence(sources) if sources is not None else None
    if ev is not None and getattr(ev, "present", False):
        for f in (e13_numbers_are_sourced("", text, ev, ignore_names=outlets)
                  + e14_quotes_are_verbatim("", text, ev)):
            out.append(Finding(f.id, "point: " + f.message.replace(
                "summary ", "", 1)))
    return out


def check_points(points, sources=None,
                 outlets: Iterable[str] = ()) -> tuple[list, list[tuple[str, list[Finding]]]]:
    """(kept, dropped) for one points field. `dropped` is (text, findings).

    The kept items are the original objects, in order, so a list written back
    is the same list less the failures.
    """
    kept: list = []
    dropped: list[tuple[str, list[Finding]]] = []
    for p in as_points(points):
        found = validate_point(p, sources, outlets)
        if found:
            dropped.append((point_text(p), found))
        else:
            kept.append(p)
    return kept, dropped


def validate_feed(cards: list[dict], expected_count: int | None = None,
                  header_count: int | None = None) -> list[Finding]:
    """Feed-level rules, against the whole displayed set."""
    out: list[Finding] = []
    out.extend(f02_duplicate_headlines(c.get("title") or "" for c in cards))
    if header_count is not None or expected_count is not None:
        out.extend(f04_count_match(header_count, len(cards), expected_count))
    return out


def summarize(findings: Iterable[Finding]) -> dict[str, int]:
    """Failures per ID, for pipeline_runs.llm_metrics["editorial"]["by_id"]."""
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.id] = counts.get(f.id, 0) + 1
    return counts
