#!/usr/bin/env python3
"""Production output verification gate for Void News.

Fetch-and-assert on what the LIVE site actually SERVES, not on a diff. This is
the check that was missing: correctness was being judged against the code change
instead of against the rendered HTML, so regressions that only appear in the
served output (a doubled Top story badge, sitewide "U. S." corruption) shipped
while every unit gate stayed green.

Usage:
    python verify_production.py <html_file> [--url <origin>]

Exit code 0 => all hard checks pass. Exit code 1 => at least one failed; every
failure prints the offending string with surrounding context so the operator can
act without re-fetching. This script does exactly ZERO network I/O — the wrapper
verify-production.sh curls the URL and hands the file in, so the same logic runs
identically in CI, locally, and against a Pages preview URL.

Parsing is deliberately regex-over-rendered-DOM (stdlib only, no bs4): the story
text is server-rendered into `story-card__summary` / `lead-summary` nodes, so we
verify precisely the bytes a reader receives.

One exception to the no-I/O rule, added 2026-09-21: `check_internal_routes_hidden`
issues three HEAD requests, because "is /command-center still served?" cannot be
answered from the homepage's bytes. It reads its origin out of the page's own
canonical link, so it needs no new plumbing, and it never fails on a network
error: only a live 200 is a defect. A second, 2026-10-02:
`check_first_party_assets_not_rate_limited` GETs `/` and the page's own
`/_next/static` assets, paced, and fails only on a 429.
"""

from __future__ import annotations

import argparse
import html as _html
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Tunables calibrated against a correct render. A check that would fire on a
# KNOWN-GOOD page is a false gate; each constant here is set so the gate passes
# on a clean fixture and fails only on real corruption.
# ---------------------------------------------------------------------------
# A real news summary runs multiple sentences. Two failures (2026-08-22 "Edward
# Williams States American Democracy Has Been Killed", a columnist's argument;
# 2026-08-25 "Israel Wants Rods From God", a Haaretz satire column rendered as a
# weapons story) each shipped as TWO sentences. On the 08-25 feed the single sub
# -300 summary was 286 chars while the next shortest was 1037 (p10), so 300 is a
# wide, clean floor: it catches a satire/opinion stub that slipped in as news and
# clears every real story by a 700+ char margin.
MIN_SUMMARY_CHARS = 300
DUP_STEM_OVERLAP = 4          # >= this many shared title stems => same story
WORDMARK_MAX = 3             # header + footer + one mobile-nav variant
DATELINE_MAX = 2             # nav + footer

# ---------------------------------------------------------------------------
# The editorial standard (2026-09-06). Every per-card TEXT rule now lives in
# pipeline/editorial/standard.py and is called from here, so the pipeline and
# this gate cannot disagree about what a publishable story is. The gate keeps
# only the HTML parsing and the page-structure rules. The stemmer and stopword
# set moved into the shared module too, retiring the vendored copy that carried
# a "keep in sync by hand" note.
#
# stdlib-only by construction: the module imports nothing heavier than nltk
# (optional), which is what verify-production.yml installs.
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline.editorial import standard as std  # noqa: E402

_title_word_stems = std.title_word_stems
MIN_SUMMARY_CHARS = std.MIN_SUMMARY_CHARS
DUP_STEM_OVERLAP = std.DUP_STEM_OVERLAP

# ---------------------------------------------------------------------------
# Legacy vendored stemmer, retained only for reference by the checks below that
# have not moved yet.
# ---------------------------------------------------------------------------
_TITLE_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "has", "have", "had", "its", "it", "as", "after", "over", "up", "that",
    "this", "not", "no", "says", "said", "new", "amid", "more", "than",
    "about", "how", "what", "why", "who", "when", "where", "which",
    "will", "would", "could", "should", "may", "might", "can",
    "reports", "report", "sources", "according", "also", "first",
    "two", "one", "three", "us", "announces", "while",
})

try:
    from nltk.stem import PorterStemmer  # type: ignore
    _STEMMER = PorterStemmer()

    def _stem(w: str) -> str:
        try:
            return _STEMMER.stem(w)
        except Exception:
            return w
except Exception:  # pragma: no cover - nltk missing
    def _stem(w: str) -> str:
        for suf in ("ations", "ation", "ing", "ies", "edly", "ed", "es", "s"):
            if len(w) > len(suf) + 2 and w.endswith(suf):
                return w[: -len(suf)]
        return w


def _title_word_stems(title: str) -> set[str]:
    """Tokenise + stopword-filter + Porter-stem a title's content words. Mirrors
    clustering/story_cluster.py::_title_word_stems (minus the wire-prefix cleaner,
    which does not change stem OVERLAP for feed headlines)."""
    words = re.findall(r"[a-z0-9](?:[a-z0-9'-]*[a-z0-9])?", (title or "").lower())
    out: set[str] = set()
    for w in words:
        if w in _TITLE_STOPWORDS or len(w) < 2:
            continue
        out.add(_stem(w))
    return out


# ---------------------------------------------------------------------------
# DOM extraction
# ---------------------------------------------------------------------------
def _decode(s: str) -> str:
    return _html.unescape(s or "").strip()


# Document-order scan of the four feed text classes (both lead + card variants),
# used to pair each headline with its own summary (Page.card_pairs).
_PAIR_SCAN_RE = re.compile(
    r'class="(lead-headline__text|story-card__headline-text|lead-summary|story-card__summary)"[^>]*>(.*?)</(?:span|p)>',
    re.DOTALL,
)


def _strip_inline(html: str) -> str:
    """Text of an element's inner HTML: comments and tags removed."""
    return re.sub(r'<[^>]+>', '', re.sub(r'<!--.*?-->', '', html, flags=re.DOTALL))


def _extract(pattern: str, doc: str) -> list[str]:
    return [_decode(m) for m in re.findall(pattern, doc, re.DOTALL)]


class Page:
    def __init__(self, doc: str, expect_count: int | None = None):
        self.raw = doc
        # Intended feed size (frontend/config/feed.json -> --expect-count).
        # Without it the count check is only self-consistent: a page that
        # rendered 12 of 20 cards and said "12 stories loaded" passed.
        self.expect_count = expect_count
        # Rendered story text nodes. A card summary is its whole <p>, inline
        # tags stripped: the card shows its last whole sentence that fits and
        # keeps the rest in a hidden span (components/CardSummary.tsx), so
        # reading only up to the first tag would measure a fragment.
        # Tags go before entities are decoded, so an escaped "<" in the text
        # can never be read as a tag.
        self.card_summaries = [_decode(_strip_inline(x)) for x in re.findall(r'class="story-card__summary"[^>]*>(.*?)</p>', doc, re.DOTALL)]
        self.lead_summaries = [_decode(_strip_inline(x)) for x in re.findall(r'class="lead-summary"[^>]*>(.*?)</p>', doc, re.DOTALL)]
        self.card_headlines = _extract(r'class="story-card__headline-text"[^>]*>([^<]*)<', doc)
        # The real lead headline text is in the __text span; the lead-headline
        # element itself opens with an sr-only "Top story." span we must skip.
        self.lead_headlines = _extract(r'class="lead-headline__text"[^>]*>([^<]*)<', doc)
        self.summaries = self.lead_summaries + self.card_summaries
        self.headlines = self.lead_headlines + self.card_headlines

    def card_pairs(self) -> list[tuple[str, str]]:
        """(headline, summary) pairs in document order. Each card renders its
        headline-text span first, then (past the Sigil) its summary span, so we
        walk the four text classes in DOM order and pair every headline with the
        NEXT summary. Pairing by position (not parallel-list index) survives a
        card that is missing one element, so a title never gets matched to the
        WRONG card's summary. Used by the title<->summary consistency check."""
        pairs: list[tuple[str, str]] = []
        pending: str | None = None
        for m in _PAIR_SCAN_RE.finditer(self.raw):
            cls = m.group(1)
            # A summary's hidden remainder is an inner span; the lazy match
            # stops at its close, so strip tags to read the whole text.
            text = _decode(_strip_inline(m.group(2)))
            if "summary" in cls and "<span" in m.group(2) and "</span>" not in m.group(2):
                text = _decode(_strip_inline(m.group(2) + self.raw[m.end():].split("</p>", 1)[0]))
            if "headline" in cls:
                pending = text
            elif "summary" in cls and pending is not None:
                pairs.append((pending, text))
                pending = None
        return pairs

    @property
    def header_story_count(self) -> int | None:
        m = re.search(r'(\d+)\s+stories\s+loaded', self.raw)
        return int(m.group(1)) if m else None

    @property
    def rendered_card_count(self) -> int:
        return len(self.headlines)

    def top_story_badges(self) -> int:
        return len(re.findall(r'sr-only">Top story', self.raw))

    def wordmark_count(self) -> int:
        return len(re.findall(r'aria-label="VOID NEWS"', self.raw))

    def dateline_count(self) -> int:
        return len(re.findall(r'class="nav-dateline-line"', self.raw))

    def h1_count(self) -> int:
        return len(re.findall(r'<h1[\s>]', self.raw))

    def footer_wordmark_count(self) -> int:
        m = re.search(r'<footer[^>]*class="[^"]*site-footer[^"]*"[^>]*>(.*?)</footer>',
                      self.raw, re.DOTALL)
        seg = m.group(1) if m else ""
        return len(re.findall(r'aria-label="VOID NEWS"', seg))


# ---------------------------------------------------------------------------
# Checks — each returns list[str] of failure messages (empty => pass)
# ---------------------------------------------------------------------------
def _visible_text(html: str) -> str:
    """What a reader sees: tags, scripts and styles removed, spacing collapsed.

    Structural checks that count markup can miss a defect the reader cannot,
    which is how the doubled wordmark survived seven reports.
    """
    out = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.DOTALL | re.I)
    out = re.sub(r"<!--.*?-->", " ", out, flags=re.DOTALL)
    out = re.sub(r"<[^>]+>", " ", out)
    return re.sub(r"\s+", " ", out).strip()


def _ctx(text: str, needle: str, pad: int = 45) -> str:
    i = text.find(needle)
    if i < 0:
        return needle
    a = max(0, i - pad)
    b = min(len(text), i + len(needle) + pad)
    return ("..." if a else "") + text[a:b].replace("\n", " ") + ("..." if b < len(text) else "")


# --- structural -------------------------------------------------------------
def check_top_story(p: Page) -> list[str]:
    n = p.top_story_badges()
    return [] if n <= 1 else [f'"Top story" badge appears {n} times (max 1). Two lead cards rendered.']


def check_wordmark(p: Page) -> list[str]:
    n = p.wordmark_count()
    if n == 0:
        return ['wordmark aria-label="VOID NEWS" not found (expected header + footer)']
    if n > WORDMARK_MAX:
        return [f'wordmark appears {n} times (max {WORDMARK_MAX}) — likely doubled']
    return []


def check_footer_wordmark(p: Page) -> list[str]:
    n = p.footer_wordmark_count()
    if n == 1:
        return []
    return [f'footer wordmark appears {n} times (expected exactly 1)']


# Minimum visible characters that must separate two wordmarks on the page.
# The header and the footer have an entire feed between them. The defect this
# catches had literally nothing.
WORDMARK_MIN_GAP_CHARS = 40

# The wordmark as the READER sees it. Its O is an SVG sigil rather than a
# letter, so stripping tags leaves "V ID NEWS": that is why a copy of the page
# text reads "20 storiesVIDNEWS VIDNEWS" and why counting markup missed it.
# The O is optional because it is not always a letter: in the live page it is
# an SVG sigil, so tag-stripping yields "V ID NEWS", while a plain render of
# the same brand yields "VOID NEWS". Both are one wordmark.
_RENDERED_WORDMARK = re.compile(r"V\s*O?\s*ID\s*NEWS")


def check_wordmark_adjacency(p: Page) -> list[str]:
    """No two wordmarks may render back to back.

    Reported seven times, and passed by both existing wordmark checks every
    time, because neither was looking where the defect was. The page carried
    THREE wordmarks: the header, one closing the feed in .edition-line, and one
    in the footer. check_wordmark counts the page total against a maximum of
    three, so three passes. check_footer_wordmark counts inside <footer> and
    finds exactly one, so that passes too. The duplication was two ADJACENT
    elements, each innocent on its own, and the page ended:

        20 stories VOID NEWS VOID NEWS See through the void.

    The rendered text is what the reader sees, so that is what this measures:
    the visible characters between consecutive wordmarks, across element
    boundaries rather than within any one of them.
    """
    vis = _visible_text(p.raw)
    marks = [(m.start(), m.end()) for m in _RENDERED_WORDMARK.finditer(vis)]
    out: list[str] = []
    for (_, end_a), (start_b, _) in zip(marks, marks[1:]):
        gap = start_b - end_a
        if gap < WORDMARK_MIN_GAP_CHARS:
            out.append(
                f'two wordmarks render {gap} visible characters apart '
                f'(min {WORDMARK_MIN_GAP_CHARS}): '
                f'"...{vis[max(0, end_a - 30):start_b + 40]}..." '
                f'the wordmark is printed twice in a row')
    return out


def check_dateline(p: Page) -> list[str]:
    n = p.dateline_count()
    return [] if 1 <= n <= DATELINE_MAX else [f'dateline appears {n} times (expected 1..{DATELINE_MAX})']


def check_h1(p: Page) -> list[str]:
    n = p.h1_count()
    return [] if n == 1 else [f'<h1> appears {n} times (expected exactly 1)']


# --- text corruption --------------------------------------------------------
# Space injected after a period inside an abbreviation / decimal / before a
# closing quote. "E. Jean" and "St. Louis" are legitimate and deliberately NOT
# matched (only the known broken initialisms + decimals + quote-hugging period).
_ABBREV_RE = re.compile(r'\bU\. S\.|\bU\. K\.|\bU\. N\.|\bE\. U\.')
_DECIMAL_RE = re.compile(r'\d\. \d')
# Space between a sentence period and a CLOSING curly quote ("hear. ”") is the
# P0-1 splitter corruption. Only closing curly quotes are flagged: a straight "
# or an opening curly “ after ". " is legitimately a new sentence that opens on a
# quotation ('politician. "The Houses of Ireland" ...'), so those must NOT fire.
_QUOTE_PERIOD_RE = re.compile(r'\. [”’]')
_DIGIT_WORD_RE = re.compile(r'\d=[A-Za-z]')
# Missing-space concatenation: lowercase directly fused to Uppercase. Allowlist
# the handful of legitimate intercaps that appear in news copy.
_CONCAT_ALLOW = {
    "iphone", "ipad", "youtube", "openai", "mcdonald", "mcdonalds", "mckinsey",
    "macbook", "deepmind", "wework", "tiktok", "tiktok", "linkedin", "playstation",
    "ebay", "paypal", "airbnb", "spacex", "biontech", "msnow", "msnbc", "foxnews",
    # Arabic phrases transliterated with an internal capital (2026-11-08: the
    # El-Sayed card's "inshaAllah" held the edition red; it is a spelling, not
    # a scrape seam).
    "inshaallah", "mashaallah",
    # Brands whose own spelling is lowercase-then-capital (2026-11-25: the
    # Sainsbury's card's "easyJet" held main red; it is the airline's name).
    "easyjet", "easyhotel", "iplayer", "ishares", "ebook", "ecommerce",
}
_CONCAT_RE = re.compile(r'\b([a-z]{3,})([A-Z][a-z]{2,})\b')
_KNOWN_CONCATS = ("Israelisettler", "Senateconfirmed", "policeofficer", "primeminister")


def _corruption_hits(regex: re.Pattern, texts: list[str], label: str, limit: int = 6) -> list[str]:
    hits: list[str] = []
    for t in texts:
        for m in regex.finditer(t):
            hits.append(f'{label}: "{_ctx(t, m.group(0))}"')
            if len(hits) >= limit:
                return hits
    return hits


def check_abbrev(p: Page) -> list[str]:
    texts = p.summaries + p.headlines
    return (_corruption_hits(_ABBREV_RE, texts, "broken abbreviation")
            + _corruption_hits(_QUOTE_PERIOD_RE, texts, "space before closing quote"))


def check_decimal(p: Page) -> list[str]:
    return _corruption_hits(_DECIMAL_RE, p.summaries + p.headlines, "broken decimal")


def check_digit_word(p: Page) -> list[str]:
    return _corruption_hits(_DIGIT_WORD_RE, p.summaries + p.headlines, "digit=word artifact")


def check_concatenation(p: Page) -> list[str]:
    texts = p.summaries + p.headlines
    hits: list[str] = []
    for known in _KNOWN_CONCATS:
        for t in texts:
            if known.lower() in t.lower():
                hits.append(f'known concatenation "{known}": "{_ctx(t, known)}"')
    for t in texts:
        for m in _CONCAT_RE.finditer(t):
            whole = (m.group(1) + m.group(2)).lower()
            if whole in _CONCAT_ALLOW:
                continue
            hits.append(f'missing-space seam "{m.group(0)}": "{_ctx(t, m.group(0))}"')
            if len(hits) >= 6:
                return hits
    return hits


# --- summary integrity ------------------------------------------------------
_TERMINAL = tuple('.!?”"’\')')


def _run_std(fn, values, limit: int = 6) -> list[str]:
    """Adapter: run a shared-standard validator over parsed page text."""
    out: list[str] = []
    for v in values:
        for finding in fn(v):
            out.append(f"[{finding.id}] {finding.message}")
    return out[:limit]


def check_summary_terminal(p: Page) -> list[str]:
    return _run_std(std.s03_terminal_punctuation, p.summaries)


def check_summary_length(p: Page) -> list[str]:
    return _run_std(std.s02_summary_length, p.summaries)


# Orphan subject-less numeric fragment: a sentence that opens on a bare figure and
# runs straight into a preposition / conjunction / dangling participle. Catches
# "375 million into Saddam-era Iraq and blacklisted over alleged ... ties." while
# leaving real leads ("54 people died in the quake") alone.
_ORPHAN_RE = re.compile(
    r'^\$?\d[\d,.]*\s*(?:million|billion|trillion|thousand|percent|%)?\s+'
    r'(?:into|over|and|for|to|with|by|from|blacklisted|accused|linked|tied|amid)\b',
    re.IGNORECASE,
)


# A period after one of these is not a sentence end: "on Friday, Oct. 16, to
# arrange a meeting" split at "Oct." and the date read as an orphan fragment
# (served 2026-10-17, a false failure on correct copy).
_NON_TERMINAL_ABBREV = (
    "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sep", "Sept", "Oct",
    "Nov", "Dec", "Mr", "Mrs", "Ms", "Dr", "St", "Sen", "Rep", "Gov", "Gen",
    "Lt", "Col", "Sgt", "Capt", "Prof", "No", "Vol", "vs", "Jr", "Sr",
)
_SENTENCE_END = re.compile(
    r'(?<=[.!?])' + ''.join(rf'(?<!\b{a}\.)' for a in _NON_TERMINAL_ABBREV) + r'\s+'
)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


# A summary sentence that opens on a lowercase subordinating conjunction is a
# dependent clause left standing by a truncation ("...PAC. when she won a seat").
_ORPHAN_SUBORDINATE_RE = re.compile(
    r'(?<=[.!?]\s)(?:when|where|which|who|whom|whose|that|because|although|'
    r'though|while|since|unless|whereas|after|before|if)\b', re.MULTILINE,
)


def check_orphan_subordinate(p: Page) -> list[str]:
    out = []
    for s in p.summaries:
        m = _ORPHAN_SUBORDINATE_RE.search(s)
        if m:
            out.append(f'orphan subordinate-clause sentence: "{_ctx(s, m.group(0))}"')
    return out[:6]


def _quote_orphans(text: str) -> bool:
    """True if `text` has an unpaired double quote (an orphan closer or an
    unclosed opener), using the same left-to-right pairing as the repair."""
    t = text.replace("“", '"').replace("”", '"')
    pending = False
    for i, ch in enumerate(t):
        if ch != '"':
            continue
        before = t[i - 1] if i > 0 else " "
        after = t[i + 1] if i + 1 < len(t) else " "
        looks_open = (not before.isalnum()) and after.strip() != ""
        if not pending:
            if looks_open:
                pending = True
            else:
                return True  # closer with no opener
        else:
            pending = False
    return pending  # unclosed opener


def check_quote_balance(p: Page) -> list[str]:
    out = []
    for s in p.summaries:
        if _quote_orphans(s):
            m = re.search(r'\S*"\S*', s)
            out.append(f'unbalanced quote (orphan): "{_ctx(s, m.group(0)) if m else s[:60]}"')
    return out[:6]


def check_orphan_numeral(p: Page) -> list[str]:
    out = []
    for s in p.summaries:
        for sent in _sentences(s):
            if _ORPHAN_RE.match(sent):
                out.append(f'orphan numeric fragment: "{sent[:110]}"')
                break
    return out[:6]


# --- duplication ------------------------------------------------------------
def check_duplicate_headlines(p: Page) -> list[str]:
    stems = [(_title_word_stems(h), h) for h in p.headlines]
    out = []
    for i in range(len(stems)):
        for j in range(i + 1, len(stems)):
            shared = stems[i][0] & stems[j][0]
            if len(shared) >= DUP_STEM_OVERLAP:
                out.append(
                    f'duplicate story ({len(shared)} shared stems '
                    f'{sorted(shared)}):\n      - "{stems[i][1]}"\n      - "{stems[j][1]}"'
                )
    return out[:8]


# --- doubled word (no space) ------------------------------------------------
# A generation stutter repeats a capitalized word with no separator (2026-08-25
# rank-1: "...separate legal case. TheThe conservative majority..."). Two IDENTICAL
# capitalized halves is a form no real word or brand takes, so this never fires on
# legitimate copy (PayPal / MacBook have different halves).
_DOUBLED_WORD_RE = re.compile(r"\b([A-Z][a-z]+)\1\b")


def check_doubled_words_legacy(p: Page) -> list[str]:
    out: list[str] = []
    for s in p.summaries + p.headlines:
        for m in _DOUBLED_WORD_RE.finditer(s):
            out.append(f'doubled word, no space: "{_ctx(s, m.group(0))}"')
    return out[:6]


# --- consistency: a card's summary must be ABOUT its own headline -----------
# Backstop for a batched-summarizer cross-assignment (2026-08-24: the "Sailor's
# Father Detained" card shipped a summary entirely about the Paramount/Warner
# merger). A genuine feed summary restates its headline's subject, so it shares
# several salient stems with the title; a cross-assigned summary shares ~none.
# Fires ONLY on the egregious zero-overlap case, and only when both sides carry
# enough signal to judge (title >= 3 salient stems, summary >= 5), so a legit
# paraphrase or a thin headline never trips it. This complements the pipeline
# guard (_summary_matches_cluster) at the served-HTML layer, catching a mismatch
# from ANY source (batch, cache, future path), not just the batch prompt.
_TS_MIN_TITLE_STEMS = 3
_TS_MIN_SUMMARY_STEMS = 5


def check_title_summary_consistency(p: Page) -> list[str]:
    out: list[str] = []
    for title, summary in p.card_pairs():
        t = _title_word_stems(title)
        s = _title_word_stems(summary)
        if len(t) < _TS_MIN_TITLE_STEMS or len(s) < _TS_MIN_SUMMARY_STEMS:
            continue  # too little signal — fail open
        if not (t & s):
            out.append(
                f'summary shares NO salient word with its headline '
                f'(likely cross-assigned):\n      headline: "{title}"'
                f'\n      summary: "{summary[:130]}..."'
            )
    return out[:6]


# --- first-person voice -----------------------------------------------------
# Void speaks in the third person. A first-person pronoun (I, we, our, us, my)
# OUTSIDE a quotation means the model embedded a source's words as indirect speech
# without converting the pronoun, so Void appears to speak as the subject
# (2026-08-25: "...a demonstration of our lethal precision", "...nations that stood
# by us"). A pronoun INSIDE a verbatim quote is legitimate. "us" is matched
# case-sensitively so the country "US"/"U.S." never trips it; bare "I" is excluded
# (Roman numerals: "Part I", "World War I"), but the unambiguous contractions
# "I'm/I've/I'll/I'd" are flagged.
_QUOTED_SPAN_GATE_RE = re.compile(r'["“][^"”“]*["”]')
_FIRST_PERSON_GATE = [
    re.compile(r"\b(?:we|our|ours|ourselves|my)\b", re.I),
    re.compile(r"\bus\b"),                       # lowercase only (US = country)
    re.compile(r"\b(?:we|I)'(?:m|re|ve|ll|d)\b", re.I),
]


def _outside_quote_gaps(s: str) -> list[str]:
    gaps: list[str] = []
    last = 0
    for m in _QUOTED_SPAN_GATE_RE.finditer(s):
        gaps.append(s[last:m.start()])
        last = m.end()
    gaps.append(s[last:])
    return gaps


def check_first_person_outside_quotes(p: Page) -> list[str]:
    return _run_std(std.e03_first_person_outside_quotes, p.summaries)


def check_doubled_words(p: Page) -> list[str]:
    return _run_std(std.s05_doubled_words, p.summaries + p.headlines)


def check_orphan_subordinate_std(p: Page) -> list[str]:
    return _run_std(std.e04_orphan_subordinate, p.summaries)


def check_quote_balance_std(p: Page) -> list[str]:
    return _run_std(std.s04_quote_balance, p.summaries)


def check_duplicate_headlines_std(p: Page) -> list[str]:
    return [f"[{f.id}] {f.message}"
            for f in std.f02_duplicate_headlines(p.headlines)][:6]


# --- ADVISORY: implemented and reported, not yet failing the build ---------
# These are the rules the CEO has not signed off on yet (docs/EDITORIAL-
# STANDARD.md). They run on every deploy so the review has real numbers, and
# --strict promotes them to hard failures. Against the 2026-09-06 feed they
# flag exactly the cards the review flagged by hand: the Mamdani card (E-05
# and E-07), the Hezbollah tunnels card (E-07 twice), the Spain card (E-08
# twice) and the Bolivia card (E-09).
def check_reputational_attribution(p: Page) -> list[str]:
    return _run_std(std.e05_reputational_attribution, p.summaries, limit=8)


def check_contested_terminology(p: Page) -> list[str]:
    return _run_std(std.e07_contested_terminology, p.summaries, limit=8)


def check_passive_evaluation(p: Page) -> list[str]:
    return _run_std(std.e08_passive_evaluation, p.summaries, limit=8)


def check_absence_of_information(p: Page) -> list[str]:
    return _run_std(std.e09_absence_of_information, p.summaries, limit=8)


def check_second_person(p: Page) -> list[str]:
    return _run_std(std.e11_second_person_outside_quotes, p.summaries, limit=8)


# --- count ------------------------------------------------------------------
def check_count_match(p: Page) -> list[str]:
    hdr = p.header_story_count
    rendered = p.rendered_card_count
    out = []
    if hdr is None:
        return ['could not find "N stories loaded" header count']
    if hdr != rendered:
        out.append(f'header says {hdr} stories but {rendered} cards rendered')
    if p.expect_count is not None and rendered != p.expect_count:
        out.append(
            f'{rendered} cards rendered but the configured feed size is '
            f'{p.expect_count} (frontend/config/feed.json)'
        )
    return out


# The Sigil carries the story's lean word twice: its aria-label ("Coverage:
# <word>. N sources.") and the printed line under the mark (.sigil__lean-label).
# They came from two different rules until 2026-09-26, so the page printed
# "Leans left" on cards it announced as "Not measured" or "Center (46)". Both
# now read storyShapeLabel; this asserts they agree in the served HTML, card by
# card. The aria-label precedes its printed line inside the same Sigil.
_SIGIL_PAIR_RE = re.compile(
    r'aria-label="Coverage: ([^".]+)\. \d+ sources?\.[^"]*"'
    r'.*?class="sigil__lean-label"[^>]*>([^<]+)<',
    re.S,
)
_SIGIL_OLD_ARIA_RE = re.compile(r'aria-label="Coverage tilt:')


# Every story card's stretch-link must be a crawlable <a href> pointing at the
# canonical /story/<uuid>/ page. Two failure modes, one check (2026-09-06):
#
#   * a bare <button> with no story URL (2026-08-21: cards near the archive
#     boundary), and
#   * an "/?story=<uuid>" homepage query link, which is what serverFeed used to
#     fall back to when a displayed card missed the printed edition. That
#     shipped on the last two to four cards for six consecutive editions.
#
# The old pair could pass VACUOUSLY: check_every_card_has_href only counted
# <button> fallbacks (zero once the fallback always produced an <a>), and
# check_href_shape returned [] when it found no anchors at all, so renaming the
# stretch-link class would have silently disabled both. Tying the anchor COUNT
# to the card count closes that.
_CARD_BUTTON_RE = re.compile(r'<button[^>]*class="[^"]*story-card__stretch-link')
_STRETCH_HREF_RE = re.compile(
    r'<a[^>]*class="[^"]*(?:story-card|lead)__stretch-link[^"]*"[^>]*href="([^"]+)"'
    r'|<a[^>]*href="([^"]+)"[^>]*class="[^"]*(?:story-card|lead)__stretch-link'
)
# Full match, basePath-aware, real UUID shape (the old [0-9a-f-]{36} accepted
# any 36 hex-or-dash characters, and .search with only an end anchor accepted
# "/anything/story/<uuid>/").
_STORY_HREF_STRICT_RE = re.compile(
    r'^(?:/void--news)?/story/'
    r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/$'
)


def check_card_anchor_coverage(p: Page) -> list[str]:
    hrefs = [a or b for a, b in _STRETCH_HREF_RE.findall(p.raw)]
    cards = p.rendered_card_count
    buttons = len(_CARD_BUTTON_RE.findall(p.raw))
    bad = [h for h in hrefs if not _STORY_HREF_STRICT_RE.match(h)]
    out = []
    if buttons:
        out.append(f'{buttons} story card(s) render as a <button> with no href (must be <a href>)')
    if cards and len(hrefs) != cards:
        out.append(f'{cards} cards rendered but {len(hrefs)} stretch-link anchors found')
    if bad:
        out.append(
            f'{len(bad)} of {cards} cards do not link to a canonical /story/<uuid>/ '
            f'page; offending: {bad[:5]}'
        )
    return out


# Regression lock for the aggregate_confidence read path. The real rev-49 formula
# (migration 076 RPC + main.py fallback) varies per cluster; the superseded proxy
# (migration 002's LEAST(1.0, COUNT/5.0)) pins every >=5-source cluster to exactly
# 1.0. If the feed's confidence values are ALL pinned high, the dead proxy path
# has leaked back in and rev-49 damping is off on the live site.
_CONF_RE = re.compile(r'\\?"aggregateConfidence\\?":([0-9.]+)')


def check_confidence_not_proxy(p: Page) -> list[str]:
    vals = [float(x) for x in _CONF_RE.findall(p.raw)]
    if len(vals) < 5:
        return []  # too few to judge
    if all(v >= 0.999 for v in vals):
        return [f'all {len(vals)} aggregateConfidence values are ~1.0 — the dead '
                f'COUNT/5 proxy (migration 002) has leaked back; rev-49 damping is off']
    return []


def check_card_sigil_label(p: Page) -> list[str]:
    out = []
    if _SIGIL_OLD_ARIA_RE.search(p.raw):
        out.append('a Sigil still carries the retired "Coverage tilt:" aria-label (the gated mean)')
    pairs = _SIGIL_PAIR_RE.findall(p.raw)
    if p.rendered_card_count and not pairs:
        out.append('no Sigil aria-label / printed lean word pair found; the check cannot run')
    for aria, printed in pairs:
        if aria.strip() != printed.strip():
            out.append(f'card prints "{printed.strip()}" but its aria-label says "{aria.strip()}"')
    return out[:8]


# Internal tooling must not be served to the public (brand audit 2026-09-21,
# F-05). /pipeline/, /command-center/ and /admin/ig/ each answered 200 with no
# link into them, no sitemap entry and no robots rule; the command center also
# shipped its password hash in the bundle. The routes are deleted and
# public/_redirects 301s the paths to home, but a redirect file is easy to drop
# in a merge, and nothing on the homepage can show that it is gone. So this
# check asks the origin directly.
#
# Origin comes from the page's own canonical link, so the check works wherever
# the gate already runs (CI, a Pages preview, a hand-run URL) with no extra
# argument. No canonical (a stripped fixture) means nothing to probe. Only a
# 200 fails: a 301, a 404 and an unreachable host are all "not exposed".
# The three engine write-ups (engine-evolution, engine-plan, engineering) sat in
# frontend/public/ until 2026-12-16 and answered 200 under the retired brand;
# they live in docs/archive/ now. Pages serves an .html file at its bare path,
# so the bare path is the one that would answer 200.
_INTERNAL_PATHS = ("/command-center/", "/admin/ig/", "/pipeline/",
                   "/engine-evolution", "/engine-plan", "/engineering")
_CANONICAL_RE = re.compile(
    r'<link[^>]+rel="canonical"[^>]+href="(https?://[^"/]+)'
    r'|<meta[^>]+property="og:url"[^>]+content="(https?://[^"/]+)'
)


def _head_status(url: str, timeout: float = 10.0) -> int | None:
    """Status of a single HEAD, redirects NOT followed. None => could not ask."""
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, method="HEAD",
                                 headers={"Cache-Control": "no-cache"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def check_internal_routes_hidden(p: Page) -> list[str]:
    m = _CANONICAL_RE.search(p.raw)
    if not m:
        return []
    origin = (m.group(1) or m.group(2)).rstrip("/")
    out = []
    for path in _INTERNAL_PATHS:
        if _head_status(f"{origin}{path}") == 200:
            out.append(
                f"{path} is served publicly (HTTP 200) at {origin}: internal "
                f"tooling must 301 to / (public/_redirects) and stay out of the build"
            )
    return out


# P0-6 (2026-10-02): Cloudflare's rate-limit rule returned 429 on /_next/static
# chunks during ONE calm load of /, and the page twice fell to Next's bare error
# screen; /sources got 284 of 406 logo requests refused. The exemption lives in
# the Cloudflare dashboard, not this repo (docs/DEPLOYMENT.md, "Rate limiting"),
# so only the served behaviour can show it is in place. This loads the page's
# own first-party assets the way one browser would, paced, and fails on any 429.
_STATIC_ASSET_RE = re.compile(r'(?:src|href)="(/_next/static/[^"?#]+)')
_ASSET_PACE_SECONDS = 0.15
_ASSET_MAX = 80


def _get_status(url: str, timeout: float = 15.0) -> int | None:
    """Status of a GET with the body drained. None => could not ask."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "VoidNews-verify/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def check_first_party_assets_not_rate_limited(p: Page) -> list[str]:
    import time

    m = _CANONICAL_RE.search(p.raw)
    if not m:
        return []
    origin = (m.group(1) or m.group(2)).rstrip("/")
    assets = list(dict.fromkeys(_STATIC_ASSET_RE.findall(p.raw)))[:_ASSET_MAX]
    limited = []
    for path in ["/"] + assets:
        if _get_status(f"{origin}{path}") == 429:
            limited.append(path)
        time.sleep(_ASSET_PACE_SECONDS)
    if not limited:
        return []
    return [
        f"{len(limited)} of {len(assets) + 1} first-party requests got HTTP 429 at "
        f"{origin} (e.g. {', '.join(limited[:4])}): the Cloudflare rate-limit "
        f"rule must exempt /_next/static/*, /logos/*, /brand/*, /audio/* "
        f"(docs/DEPLOYMENT.md)"
    ]


# Withdrawn audio must not stay reachable by URL. Issue #26's episode of The
# Argument was withdrawn in rev 84 (it speaks passages a published correction
# removed), yet on 2026-10-02 these paths still answered 206 audio/mpeg: the
# row was cleared and the files were left. History episodes the manifest marks
# `audio_withdrawn` (their script was corrected after the render) are held to
# the same rule. A 2xx that is not an HTML page fails; a 404, a 301 and the
# site's own HTML 404 page all mean "not served".
_WITHDRAWN_AUDIO_PATHS = (
    "/audio/weekly-world/2026-09-21-am.mp3",
    "/audio/weekly-world/2026-09-21-am.chapters.json",
    "/audio/weekly-world/latest.mp3",
    "/audio/weekly-world/latest.chapters.json",
)
_HISTORY_MANIFEST = Path(__file__).resolve().parents[1] / "frontend/public/data/history-audio.json"


def _withdrawn_history_paths() -> list[str]:
    try:
        eps = json.loads(_HISTORY_MANIFEST.read_text(encoding="utf-8")).get("episodes") or {}
    except (OSError, ValueError):
        return []
    return [f"/audio/history/{slug}.mp3" for slug, ep in sorted(eps.items())
            if isinstance(ep, dict) and ep.get("audio_withdrawn")]


def _withdrawn_radio_paths() -> list[str]:
    """On Air episodes a radio correction withdrew (corrections.json, rev 86)."""
    try:
        from pipeline.editorial import corrections as _corr
        return _corr.withdrawn_audio()
    except Exception:
        return []


def _head(url: str, timeout: float = 10.0) -> tuple[int | None, str]:
    """(status, content-type) of one HEAD, redirects not followed."""
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, method="HEAD", headers={"Cache-Control": "no-cache"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", "") if e.headers else ""
    except Exception:
        return None, ""


def check_withdrawn_audio_gone(p: Page) -> list[str]:
    m = _CANONICAL_RE.search(p.raw)
    if not m:
        return []
    origin = (m.group(1) or m.group(2)).rstrip("/")
    out = []
    for path in list(_WITHDRAWN_AUDIO_PATHS) + _withdrawn_history_paths() + _withdrawn_radio_paths():
        status, ctype = _head(f"{origin}{path}")
        if status is not None and 200 <= status < 300 and "text/html" not in ctype.lower():
            out.append(f"{path} is still served (HTTP {status}, {ctype or 'no type'}) at "
                       f"{origin}: withdrawn audio must 404")
    return out


# A-01 (rev 86 WS-R): no served /story page carries an E-16 topic-shift
# opener. 146 archived cards opened a sentence with "Separately," (another
# story's sentence, let in by the cluster) on permanent pages; the export now
# removes it and marks the row auto_corrected. Checked on the homepage's own
# cards (no I/O), then on the served /story pages of the repaired rows, read
# from the committed archive. Those GETs are paced and capped, and a network
# error is a skip, never a failure: only a live page carrying the opener is a
# defect.
_BUILD_DATA = Path(__file__).resolve().parents[1] / "frontend/build-data"
_A01_SAMPLE = 8
_DD_SUMMARY_RE = re.compile(r'class="dd-summary"[^>]*>(.*?)</div>', re.DOTALL)
# Mirrors pipeline/editorial/corrections.py _AFTER_QUOTE.
_AFTER_QUOTE = re.compile("(?<=[.!?][\"\u201d\u2019'])\\s+(?=[A-Z\u201c\"])")


def _get(url: str, timeout: float = 10.0) -> str | None:
    import urllib.request
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache",
                                               "User-Agent": "void-verify-production"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def check_story_no_topic_shift(p: Page) -> list[str]:
    out = []
    for s in p.summaries:
        for f in std.e16_topic_shift(s):
            out.append(f"homepage card: {f.message}")
    m = _CANONICAL_RE.search(p.raw)
    if not m:
        return out
    origin = (m.group(1) or m.group(2)).rstrip("/")
    from pipeline.utils.archive_store import load_archive
    try:
        rows = load_archive(_BUILD_DATA)
    except (OSError, ValueError):
        return out
    repaired = sorted(r["id"] for r in rows if isinstance(r, dict) and r.get("auto_corrected"))
    import time
    for rid in repaired[:_A01_SAMPLE]:
        page = _get(f"{origin}/story/{rid}/")
        if page is None:
            continue
        for block in _DD_SUMMARY_RE.findall(page):
            # One paragraph per <p>: joined, "end.</p><p>Separately" would
            # read as one sentence and hide the opener.
            paras = re.findall(r"<p[^>]*>(.*?)</p>", block, re.DOTALL) or [block]
            text = "\n\n".join(_decode(_strip_inline(x)) for x in paras)
            # A sentence that ends inside a quotation runs into the next one
            # in standard.sentences; break there so the opener is seen.
            text = _AFTER_QUOTE.sub("\n\n", text)
            for f in std.e16_topic_shift(text):
                out.append(f"/story/{rid}/: {f.message}")
        time.sleep(0.3)
    return out


# ---------------------------------------------------------------------------
# Grounded rules on the SERVED cards (rev 86, factual rigor plan gap 8).
#
# E-13, E-14 and E-16 ran at write time and nowhere after, and the index the
# pipeline commits (frontend/build-data/grounding/) was read by nothing. This
# reads each served card against the record for the cluster it came from,
# matched by headline in the committed feed.json, with the same classifier as
# scripts/audit_grounding.py (pipeline/validation/rigor.audit_text). A
# confirmed finding fails. A finding the record cannot confirm (a format-2 or
# export-stage index, 300-character stubs behind a card not written that run)
# is reported under ADVISORY and never fails: stubs prove nothing absent.
# ---------------------------------------------------------------------------
BUILD_DATA = Path(__file__).resolve().parent.parent / "frontend" / "build-data"
GROUNDING_REPORT: list[str] = []


def _title_key(t: str) -> str:
    return re.sub(r"\s+", " ", _decode(t or "")).strip().lower()


def check_served_grounding(p: Page, build: Path | None = None) -> list[str]:
    from pipeline.validation import rigor
    build = Path(build or BUILD_DATA)
    feed_path = build / "feed.json"
    if not feed_path.exists():
        GROUNDING_REPORT.append(f"no committed feed at {feed_path}: served grounding not checked")
        return []
    feed = json.loads(feed_path.read_text(encoding="utf-8"))
    by_title = {_title_key(c.get("title") or ""): c for c in feed.get("clusters") or []}
    fresh = rigor.fresh_ids(rigor.run_counters(build, feed.get("builtAt")))
    out: list[str] = []
    matched = 0
    for headline, summary in p.card_pairs():
        c = by_title.get(_title_key(headline))
        if not c:
            continue
        matched += 1
        cid = str(c.get("id") or "")
        rec = rigor.load_record(build, cid)
        state = rigor.evidence_state(rec, None if fresh is None else cid in fresh)
        from pipeline.editorial import grounding as _g
        v = _g.Verifier(rec) if rec else None
        for f in rigor.audit_text(headline, summary, v, where="card", state=state):
            line = f"{cid[:8]} {f['rule']}: {f['message'][:140]}"
            if f["status"] == "confirmed":
                out.append(line)
            else:
                GROUNDING_REPORT.append(f"[{f['status']}: {state}] {line}")
    GROUNDING_REPORT.insert(0, f"served grounding: {matched} card(s) matched to the committed index")
    return out


CHECKS = [
    ("grounding: served cards carry no confirmed E-13/E-14/E-16 finding",
     check_served_grounding),
    ("structural: single Top story", check_top_story),
    ("structural: wordmark not doubled", check_wordmark),
    ("structural: single dateline", check_dateline),
    ("structural: footer wordmark exactly once", check_footer_wordmark),
    ("structural: no two wordmarks render back to back", check_wordmark_adjacency),
    ("structural: exactly one h1", check_h1),
    ("corruption: abbreviations / quotes", check_abbrev),
    ("corruption: decimals", check_decimal),
    ("corruption: digit=word", check_digit_word),
    ("corruption: missing-space concatenation", check_concatenation),
    ("corruption: doubled word (S-05)", check_doubled_words),
    ("integrity: summaries terminated (S-03)", check_summary_terminal),
    ("integrity: summary min length (S-02)", check_summary_length),
    ("integrity: no orphan numeric fragment", check_orphan_numeral),
    ("integrity: no orphan subordinate clause (E-04)", check_orphan_subordinate_std),
    ("integrity: quotes are balanced (S-04)", check_quote_balance_std),
    ("duplication: no duplicate headlines (F-02)", check_duplicate_headlines_std),
    ("consistency: summary matches its headline", check_title_summary_consistency),
    ("voice: no first-person pronoun outside quotes (E-03)", check_first_person_outside_quotes),
    ("count: header matches rendered", check_count_match),
    ("consistency: card lean word == its aria-label (Sigil)", check_card_sigil_label),
    ("structural: every card links to /story/<uuid>/", check_card_anchor_coverage),
    ("integrity: confidence is real (not COUNT/5 proxy)", check_confidence_not_proxy),
    ("exposure: internal tooling routes are not served", check_internal_routes_hidden),
    ("availability: first-party assets are not rate-limited (P0-6)",
     check_first_party_assets_not_rate_limited),
    ("exposure: withdrawn audio is not served", check_withdrawn_audio_gone),
    ("A-01 correction: no served /story carries an E-16 topic-shift opener",
     check_story_no_topic_shift),
]

# Reported on every run, promoted to hard failures by --strict once the
# editorial standard is signed off. See docs/EDITORIAL-STANDARD.md.
ADVISORY_CHECKS = [
    ("editorial: reputational claims carry attribution (E-05)", check_reputational_attribution),
    ("editorial: no contested terminology in Void's voice (E-07)", check_contested_terminology),
    ("editorial: no unattributed passive evaluation (E-08)", check_passive_evaluation),
    ("editorial: not mostly absence of information (E-09)", check_absence_of_information),
    ("editorial: no second-person pronoun outside quotes (E-11)", check_second_person),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("html_file")
    ap.add_argument("--url", default="(local file)")
    ap.add_argument(
        "--strict", action="store_true",
        help="promote the ADVISORY editorial checks to hard failures "
             "(see docs/EDITORIAL-STANDARD.md)",
    )
    ap.add_argument(
        "--expect-count", type=int, default=None,
        help="intended feed size (frontend/config/feed.json displayed); when "
             "given, the count check asserts the page rendered exactly this many cards",
    )
    ap.add_argument(
        "--build-data", default=None,
        help="the committed build-data directory holding feed.json and the "
             "grounding index (default: this checkout's frontend/build-data)",
    )
    args = ap.parse_args()
    if args.build_data:
        global BUILD_DATA
        BUILD_DATA = Path(args.build_data)

    with open(args.html_file, encoding="utf-8", errors="replace") as fh:
        doc = fh.read()

    p = Page(doc, expect_count=args.expect_count)
    print(f"Verifying: {args.url}")
    print(f"  parsed {len(p.headlines)} headlines, {len(p.summaries)} summaries, "
          f"header count {p.header_story_count}\n")

    total_fail = 0
    checks = list(CHECKS) + (list(ADVISORY_CHECKS) if args.strict else [])
    for name, fn in checks:
        try:
            failures = fn(p)
        except Exception as e:  # a check crashing must not mask a real problem
            failures = [f"check raised {type(e).__name__}: {e}"]
        if failures:
            total_fail += len(failures)
            print(f"[FAIL] {name}")
            for f in failures:
                print(f"    - {f}")
        else:
            print(f"[ ok ] {name}")

    if not args.strict:
        advisory = 0
        lines = []
        for name, fn in ADVISORY_CHECKS:
            try:
                failures = fn(p)
            except Exception as e:  # never let an advisory check break the gate
                failures = [f"check raised {type(e).__name__}: {e}"]
            if failures:
                advisory += len(failures)
                lines.append(f"[warn] {name}")
                lines.extend(f"    - {f}" for f in failures)
        print()
        if lines:
            print(f"ADVISORY ({advisory} finding(s), not failing the build "
                  f"until the editorial standard is signed off; --strict to enforce):")
            for line in lines:
                print(line)
        else:
            print("ADVISORY: no editorial findings")

    if GROUNDING_REPORT:
        print()
        for line in GROUNDING_REPORT:
            print(f"[grounding] {line}")

    print()
    if total_fail:
        print(f"GATE FAILED: {total_fail} issue(s) in served output at {args.url}")
        return 1
    print(f"GATE PASSED: served output at {args.url} clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
