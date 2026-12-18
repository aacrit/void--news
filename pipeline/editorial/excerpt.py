"""The attributed excerpt: what a card prints when no model wrote its summary.

CEO decision, 2026-12-17. When the AI summary quota runs out, the summary
floor (step 8d.6) used to build a "rule-based summary" out of member article
text and print it as Void's summary. An audit found one (cluster 0f05aef4,
rank 15) whose every sentence was a source's sentence verbatim: publisher
prose in Void's voice, and 13 such cards reached the top twenty in 30 days.

The rule now:

  * A rule-based card prints ONE verbatim sentence from ONE source article, at
    most 30 words, with the outlet named, and the card renders it as a
    quotation from that outlet. It is carried in the data explicitly
    (`summary_kind = "excerpt"`, `excerpt_outlet`), never inferred from text.
  * The sentence is picked deterministically: the first sentence of the
    highest-ranked source (on-topic first, then roster tier, then the earliest
    published, then the URL) that is 12 to 30 words, a complete sentence,
    clear of the kill list and of any dash. Only each source's FIRST sentence
    is considered, so the excerpt is the outlet's own lede, never a sentence
    lifted from the middle of its reporting.
  * When no source qualifies the card is headline plus sources only
    (`summary_kind = "headline_only"`, empty summary).
  * The ordering rule (rule-based cards rank after every written card) lives
    in `utils/display_window.py`, `written_first`.

Because the sentence is the source's own, E-13 and E-14 hold by construction:
every number and every quotation in it is in the source.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

try:
    from utils.prohibited_terms import find_prohibited
    from utils.summary_hygiene import clean_feed_summary, is_raw_excerpt
except ImportError:  # imported as pipeline.editorial.excerpt
    from pipeline.utils.prohibited_terms import find_prohibited
    from pipeline.utils.summary_hygiene import clean_feed_summary, is_raw_excerpt

RULE_BASED_TIER = "rule_based"
KIND_EXCERPT = "excerpt"
KIND_HEADLINE_ONLY = "headline_only"
KINDS = (KIND_EXCERPT, KIND_HEADLINE_ONLY)

EXCERPT_MIN_WORDS = 12
EXCERPT_MAX_WORDS = 30

#: Roster tier fill order, the same one the print archive caps members by.
_TIER_ORDER = {"us_major": 0, "international": 1, "independent": 2}

# Any dash a reader would see as one: em, en, figure, horizontal bar, minus,
# a double hyphen, and a hyphen standing alone between spaces. A hyphen inside
# a compound word ("long-range") is not a dash.
_DASH = re.compile(r"[\u2012\u2013\u2014\u2015\u2212]|--|\s-\s|^-|-$")
_URLISH = re.compile(r"https?://|www\.|@\w|\.(?:com|org|net)\b", re.I)
# A sentence end: terminal punctuation, optionally closed by a quote or a
# bracket, followed by whitespace and something that can open a sentence.
_SENT_END = re.compile(r"[.!?][\"'\u201d\u2019)\]]*(?=\s+[\"'\u201c\u2018(\[]?[A-Z0-9])")
# Words that end in a full stop without ending a sentence.
_ABBREV = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|Gen|Lt|Col|Sgt|Capt|Gov|Sen|Rep|Rev|St|Jr|Sr|"
    r"No|vs|etc|Inc|Corp|Ltd|Co|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    r"|\b[A-Z]|(?:\b[A-Za-z]\.)+[A-Za-z])\.$"
)
_OPENS = re.compile(r"^[\"\u201c\u2018']?[A-Z0-9]")
_CLOSES = re.compile(r"[.!?][\"'\u201d\u2019)\]]*$")
_WORD = re.compile(r"\S+")
_KEYWORD = re.compile(r"[a-z][a-z'-]{3,}")
_STOP = frozenset(
    "that this with from have will into over after about their they them than "
    "were been what when where which while says said more most some also amid "
    "says year years week news report reports".split()
)


def word_count(text: str) -> int:
    return len(_WORD.findall(text or ""))


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def first_sentence(text: str) -> str:
    """The text up to its first sentence end, whitespace collapsed.

    A full stop after an abbreviation or an initial ("U.S.", "Mr.") is not a
    sentence end. Returns "" when the text never ends a sentence (a blurb cut
    off mid-sentence is not a sentence).
    """
    s = _collapse(text)
    if not s:
        return ""
    for m in _SENT_END.finditer(s):
        cand = s[:m.end()].strip()
        if _ABBREV.search(cand.rstrip("\"'\u201d\u2019)]")):
            continue
        return cand
    # The whole text may itself be one sentence.
    if _CLOSES.search(s) and not _ABBREV.search(s.rstrip("\"'\u201d\u2019)]")):
        return s
    return ""


def _balanced(s: str) -> bool:
    return (s.count('"') % 2 == 0
            and s.count("\u201c") == s.count("\u201d")
            and s.count("(") == s.count(")")
            and s.count("[") == s.count("]"))


def sentence_problems(sentence: str, titles: Iterable[str] = ()) -> list[str]:
    """Why `sentence` may not be printed as an excerpt ([] when it may)."""
    s = sentence or ""
    out: list[str] = []
    n = word_count(s)
    if n < EXCERPT_MIN_WORDS:
        out.append(f"{n} words, under {EXCERPT_MIN_WORDS}")
    if n > EXCERPT_MAX_WORDS:
        out.append(f"{n} words, over {EXCERPT_MAX_WORDS}")
    if not _OPENS.search(s) or not _CLOSES.search(s) or not _balanced(s):
        out.append("not a complete sentence")
    if "\n" in s or _URLISH.search(s):
        out.append("carries a link or a line break")
    if _DASH.search(s):
        out.append("carries a dash")
    hits = find_prohibited(s)
    if hits:
        out.append(f"kill list: {', '.join(hits)}")
    if is_raw_excerpt(s) or clean_feed_summary(s).strip() != s.strip():
        out.append("reads as a raw scrape")
    norm = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    for t in titles:
        tn = re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()
        if tn and (norm == tn or norm.startswith(tn) and len(norm) <= len(tn) + 25):
            out.append("repeats a headline")
            break
    return out


def _keywords(text: str) -> set:
    return {w for w in _KEYWORD.findall((text or "").lower()) if w not in _STOP}


def rank_sources(articles: list[dict], title: str = "") -> list[dict]:
    """Member articles in the order the excerpt is drawn from.

    On-topic with the card's headline first (an over-merged cluster's longest
    member is often another story), then roster tier, then the earliest
    published, then the URL, so the choice never depends on fetch order.
    """
    kw = _keywords(title)

    def key(a: dict):
        on_topic = 0 if (not kw or kw & _keywords(a.get("title") or "")) else 1
        return (on_topic,
                _TIER_ORDER.get((a.get("tier") or "").strip(), 3),
                str(a.get("published_at") or "9999"),
                str(a.get("url") or a.get("id") or ""))

    return sorted(articles, key=key)


def pick_attributed_excerpt(articles: list[dict], title: str = "") -> Optional[dict]:
    """{"text", "outlet", "article_id", "url"} or None.

    Each source offers its FIRST sentence only: the body's when the body is
    there, else the feed blurb's. The first source whose first sentence passes
    `sentence_problems` and whose outlet is named wins.
    """
    titles = [title] + [a.get("title") or "" for a in articles]
    for a in rank_sources(articles, title):
        outlet = _collapse(a.get("source_name") or "")
        if not outlet:
            continue
        seen = set()
        for field in ("full_text", "summary"):
            sent = first_sentence(a.get(field) or "")
            if not sent or sent in seen:
                continue
            seen.add(sent)
            if not sentence_problems(sent, titles):
                return {"text": sent, "outlet": outlet,
                        "article_id": a.get("id"), "url": a.get("url")}
    return None


def floor_payload(articles: list[dict], title: str = "") -> dict:
    """The story_clusters fields the summary floor writes for a rule-based card."""
    ex = pick_attributed_excerpt(articles, title)
    if ex:
        return {"summary": ex["text"], "summary_tier": RULE_BASED_TIER,
                "summary_kind": KIND_EXCERPT, "excerpt_outlet": ex["outlet"]}
    return {"summary": "", "summary_tier": RULE_BASED_TIER,
            "summary_kind": KIND_HEADLINE_ONLY, "excerpt_outlet": None}


def card_problems(card: dict) -> list[str]:
    """Why a card's summary fields break the rule ([] when they keep it).

    A written card must not claim to be an excerpt; a rule-based card must be
    an attributed excerpt of at most 30 words with an outlet, or headline only
    with no summary at all.
    """
    tier = (card.get("summary_tier") or "").strip()
    kind = card.get("summary_kind")
    summary = (card.get("summary") or "").strip()
    outlet = (card.get("excerpt_outlet") or "").strip()
    if tier != RULE_BASED_TIER:
        if kind or outlet:
            return [f"a {tier or 'untiered'} card carries summary_kind={kind!r}"]
        return []
    if kind == KIND_EXCERPT:
        out = []
        if not outlet:
            out.append("an excerpt with no outlet")
        if not summary:
            out.append("an excerpt with no sentence")
        elif word_count(summary) > EXCERPT_MAX_WORDS:
            out.append(f"an excerpt of {word_count(summary)} words")
        return out
    if kind == KIND_HEADLINE_ONLY:
        return ["headline only, yet a summary is printed"] if summary else []
    return [f"a rule-based card with summary_kind={kind!r} (Void's voice over "
            f"source text)"]


def normalize_card(card: dict) -> dict:
    """Make a card's summary fields keep the rule, in place; returns the card.

    Run at export over every card and every archive row. A written card loses
    any stale excerpt marking (the LLM rewrote it after the floor did). A
    rule-based card that is not a valid excerpt, which includes every card the
    floor wrote before 2026-12-17 as prose in Void's voice, becomes headline
    only: the text is dropped, never re-labelled as a quotation, because
    nothing records which outlet it came from.
    """
    tier = (card.get("summary_tier") or "").strip()
    if tier != RULE_BASED_TIER:
        # Absent, not null: the archive carries thousands of written rows.
        card.pop("summary_kind", None)
        card.pop("excerpt_outlet", None)
        return card
    if card_problems(card):
        card["summary"] = ""
        card["summary_kind"] = KIND_HEADLINE_ONLY
        card["excerpt_outlet"] = None
    else:
        card["excerpt_outlet"] = (card.get("excerpt_outlet") or None)
    return card
