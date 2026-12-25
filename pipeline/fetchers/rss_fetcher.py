"""
RSS feed fetcher for the void --news pipeline.

Fetches articles from RSS feeds using feedparser, with parallel
execution via ThreadPoolExecutor.
"""

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import defusedxml
# Harden Python's stdlib XML parsers (sax, etree, expat, pulldom, etc.) against
# billion-laughs / external-entity attacks. feedparser falls back to several of
# these when its preferred parser isn't available, so we route them through
# defusedxml's safe replacements before any feed parsing happens.
defusedxml.defuse_stdlib()

import feedparser
import requests

from utils.safe_requests import safe_get

# Dead-feed quarantine (migration 051). Sources with >=5 consecutive failures
# are skipped this run. A successful fetch resets the counter, and since
# 2026-12-16 one seventh of the quarantined feeds are re-probed each run
# (REPROBE_DAYS, a fixed rotation by day), so a feed that came back is found
# within a week instead of never. The list had only grown: 288 skipped on
# 11-16, 317 on 12-16, MSNBC and CBC News among them (pipeline audit F-12).
QUARANTINE_THRESHOLD = 5
REPROBE_DAYS = 7

# A failure that says nothing about the FEED does not count toward quarantine
# (2026-12-16, pipeline audit F-11). Every Google News request answered 503 on
# 11-25, 11-28 and 12-02; five such days would have quarantined all ~225 GN
# outlets for good. A rate limit, a server error, a timeout or a dropped
# connection is recorded as the feed's last status and leaves the counter
# where it was. Dead URLs (404/410), refusals (401/403), TLS, DNS, an empty
# feed and a non-feed still count.
TRANSIENT_CAUSES = ("http_429", "timeout", "connection")

# When more than this share of one feed class (direct, google_news) fails in a
# single run, the outage is ours or the proxy's, not each feed's: nothing in
# that class is incremented this run.
CLASS_OUTAGE_SHARE = 0.5

# WHY A FEED FAILED, recorded on every failure in sources.last_fetch_status, so a
# quarantined feed always carries its cause (P2-6, rev 85). The old statuses
# were http_4xx / http_5xx / parse_error / other: a 429 rate limit, a 403 block
# and a 404 dead URL all read http_4xx, an SSL failure and a refused
# connection both read "other", and an empty Google News search read
# "parse_error". 260 of 1,061 sources were quarantined on 2026-10-01 with no way
# to tell which of those they were. `scripts/roster/quarantine_report.py`
# prints the counts per cause; tests/test_quarantine_causes.py holds the list.
#
#   http_<code>   the server answered with that status (http_429, http_403, ...)
#   timeout       no answer within FEED_TIMEOUT
#   ssl           the TLS handshake or certificate failed
#   dns           the host does not resolve
#   connection    refused, reset or unreachable
#   blocked       refused by our own SSRF guard (private or metadata address)
#   empty         a well-formed feed with no entries
#   parse_error   not a feed (HTML, truncated XML)
#   stale         NOT a failure: entries, all older than MAX_ARTICLE_AGE_DAYS.
#                 Recorded so the report can show it; it resets the counter like ok.
#   other         anything else; the exception class is printed in the run log
FAILURE_CAUSES = ("timeout", "ssl", "dns", "connection", "blocked", "empty",
                  "parse_error", "other")
NON_FAILURE_STATUSES = ("ok", "stale")


def is_known_status(status: str | None) -> bool:
    """True for a status this module writes (http_<3 digits> or a named cause)."""
    if not status:
        return False
    if status.startswith("http_"):
        return status[5:].isdigit() and len(status) == 8
    return status in FAILURE_CAUSES or status in NON_FAILURE_STATUSES


def is_transient(status: str | None) -> bool:
    """A failure that does not count toward quarantine: 429, any 5xx, a
    timeout or a dropped connection."""
    if not status:
        return False
    if status in TRANSIENT_CAUSES:
        return True
    return status.startswith("http_5") and len(status) == 8 and status[5:].isdigit()


def feed_class(rss_url: str | None) -> str:
    """The same split as `validation.engine_health.feed_class`."""
    return "google_news" if rss_url and "news.google.com" in rss_url else "direct"


def _rotation_slot(key: str) -> int:
    import zlib
    return zlib.crc32(str(key).encode("utf-8")) % REPROBE_DAYS


def reprobe_today(quarantined: list[dict], day: int | None = None) -> list[dict]:
    """The quarantined feeds re-probed this run: about one in REPROBE_DAYS,
    chosen by a stable hash of the slug against the UTC day, so every feed
    comes up once a week and the same feed comes up on a rerun the same day."""
    if day is None:
        day = datetime.now(timezone.utc).date().toordinal()
    slot = day % REPROBE_DAYS
    return [s for s in quarantined
            if _rotation_slot(s.get("id") or s.get("db_id") or s.get("name") or "") == slot]


def classify_fetch_error(exc: BaseException) -> str:
    """The cause recorded for a fetch that raised. Order matters: requests'
    SSLError is a ConnectionError, and the SSRF guard's error is a RequestException."""
    from utils.safe_requests import BlockedAddressError
    if isinstance(exc, requests.exceptions.Timeout):
        return "timeout"
    if isinstance(exc, requests.exceptions.HTTPError):
        status = getattr(getattr(exc, "response", None), "status_code", 0) or 0
        return f"http_{status}" if 100 <= status <= 599 else "other"
    if isinstance(exc, requests.exceptions.SSLError):
        return "ssl"
    if isinstance(exc, BlockedAddressError):
        return "dns" if "dns resolution failed" in str(exc).lower() else "blocked"
    if isinstance(exc, requests.exceptions.ConnectionError):
        msg = str(exc).lower()
        if "ssl" in msg or "certificate" in msg:
            return "ssl"
        if ("name or service not known" in msg or "nodename nor servname" in msg
                or "temporary failure in name resolution" in msg or "getaddrinfo" in msg):
            return "dns"
        return "connection"
    return "other"


# --- Junk content filters (applied before scraping to save time) ---

# URLs that are not news articles (pagination, author pages, admin, etc.)
JUNK_URL_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r'/page/\d+',           # Pagination (slash-separated)
        r'page-\d+',            # Pagination (hyphenated, e.g. Chicago Tribune)
        r'/author/',            # Author pages
        r'/tag/',               # Tag listing pages
        r'/category/',          # Category listing pages
        r'/search\?',           # Search results
        r'/wp-admin',           # WordPress admin pages
        r'/feed/?$',            # Feed pages themselves
        r'/gallery/',           # Photo galleries (not articles)
        r'/slideshow/',         # Slideshows
    )
]

# Titles that signal non-article content
JUNK_TITLE_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r'^donate',             # Donation pages
        r'^subscribe',          # Subscription pages
        r'^sign\s*up',          # Sign up pages
        r'^sponsored[:\s]',     # Sponsored content
        r'- page \d+',          # Pagination in title
        r'page \d+.*chicago tribune',  # Chicago Tribune pagination pages
        r'^[\w\s]+ - page \d+',  # Generic "Name - Page N" pagination
        r'^developing story$',  # Generic placeholder title
        r'^newsletter',         # Non-news newsletter content
        r'^top news.*latest',   # RSS feed index pages
        r'^latest videos',      # Video index pages ("Latest Videos - CNN")
        r'^(world|europe|asia|americas?|business|sport|science)\s*[-–—]\s*', # RSS section pages ("Europe - The Economist")
        r'^photo:?\s',          # Photo captions
        r'^video:?\s',          # Video-only content
        r'^photos?:?\s',        # Photo galleries
        r'^gallery:?\s',        # Gallery pages
        r'everything you need to know about .+ day\b',  # Commerce/shopping roundups
        r'\bbest .+ deals\b',   # Shopping deal roundups
        r'\bbest .+ gifts\b',   # Gift guide roundups
        # Economist/outlet section-page entries: "Finance & economics - The Economist"
        # Catches titles that are bare category labels (1-4 words, no verb/number)
        # followed by " - <Outlet Name>" with no actual news content
        r'^[\w\s&]+\s+[-–—]\s+the\s+economist\s*$',  # "Finance & economics - The Economist"
        # Wire-service digest / roundup titles (not individual stories)
        r'\bnews\s+(?:summary|digest|wrap(?:up)?|roundup|bulletin)\b',  # "Yonhap news summary"
        r'\bdaily\s+(?:briefing|digest|roundup|bulletin|wrap)\b',       # "Daily briefing"
        r'\bmorning\s+(?:briefing|digest|roundup|bulletin)\b',          # "Morning briefing"
        r'\bevening\s+(?:briefing|digest|roundup|bulletin)\b',          # "Evening briefing"
        # Puzzle/crossword/game entries slipping through from magazine feeds
        r'\b(?:mini\s+)?crossword\b',   # "Mini crossword for Mar 19th 2026"
        r'\bobituaries?\s*[-–—]',       # "Notable obituaries - The Economist"
    )
]

# Maximum article age in days (reject stale evergreen content)
MAX_ARTICLE_AGE_DAYS = 2

# Minimum title length (catches junk like "CNN", "BTS", etc.)
MIN_TITLE_LENGTH = 10


# Patterns to strip from the beginning of RSS summaries
# Photo credits, file photo prefixes, and image attributions
_PHOTO_CREDIT_PATTERN = re.compile(
    r"^(?:FILE\s*(?:PHOTO\s*)?[-\u2014\u2013]\s*)"  # FILE - , FILE PHOTO -
    r"|^(?:(?:Photo|Image|Credit|Caption)\s*:\s*)"    # Photo: , Image: , Credit:
    r"|^(?:[\w\s,.']+\s+(?:/|via)\s+[\w\s,.]+(?:Images?|Photos?|Press|News|AFP|Reuters|AP|Getty|Corbis|Sipa|Alamy|EPA|Zuma|Anadolu|Xinhua)\s*)"  # Name / Agency
, re.IGNORECASE | re.MULTILINE)


def _clean_summary(summary: str) -> str:
    """Strip photo credits and file photo prefixes from the start of summaries."""
    if not summary:
        return summary
    # Apply pattern repeatedly (some summaries stack credits)
    cleaned = summary
    for _ in range(3):
        new = _PHOTO_CREDIT_PATTERN.sub("", cleaned, count=1).strip()
        if new == cleaned:
            break
        cleaned = new
    return cleaned


# Maximum number of parallel feed fetches
# RSS fetching is pure I/O — 50 workers for 419 sources keeps throughput high
MAX_WORKERS = 50

# Timeout per feed in seconds
# Most healthy feeds respond in <5s; 15s catches slow CDNs without blocking
FEED_TIMEOUT = 15

# RATE LIMITS (A9, 2026-12-20 / 12-24 audits). 50 workers sent ~300 Google News
# searches at once and news.google.com answered 429 to 3 to 14 of them a day
# (12-20: 14, 12-21: 14, 12-22: 0, 12-23: 3, 12-24: 6); the TownNews/BLOX
# `/search/?f=rss` feeds (Lee papers: omaha.com, journalstar.com,
# bismarcktribune.com, qctimes.com ...; and Dayton Daily News, WV Gazette,
# Daily Post on the same CMS) answered 429 to 1 to 3 more. Nothing retried, so
# each 429 was a feed missing from the edition. Each group now has its own
# pool of RATE_LIMIT_CONCURRENCY workers (never blocking the main pool's
# 50), a 429 is retried once after a backoff, and the run's count is written
# to pipeline_runs.llm_metrics["rate_limits"], which engine_health copies into
# engine.json. A group that is still running after RATE_GROUP_BUDGET_S (a
# day on which every request hangs to its timeout) fetches nothing more and
# records "timeout", a transient cause, so a slow day cannot lengthen the
# fetch by more than the budget or quarantine anything.
RATE_LIMIT_CONCURRENCY = 4
RETRY_429_BACKOFF_S = 3.0         # without a Retry-After
RETRY_429_MAX_WAIT_S = 10.0       # a Retry-After longer than this is capped
RATE_GROUP_BUDGET_S = 300.0         # ~265 Google News feeds a run; at 0.2-0.6 s each (measured) four at a time take 15-40 s
_TOWNNEWS_SEARCH_RE = re.compile(r"/search/\?f=rss", re.I)
_sleep = time.sleep               # tests replace it

_rate_lock = threading.Lock()
_rate_stats: dict = {}


def rate_group(rss_url: str | None) -> str | None:
    """The rate-limited host group a feed belongs to, or None."""
    if not rss_url:
        return None
    host = (urlparse(rss_url).hostname or "").lower()
    if host == "news.google.com":
        return "google_news"
    if _TOWNNEWS_SEARCH_RE.search(rss_url):
        return "townnews_search"
    return None


def _reset_rate_stats_unlocked() -> None:
    _rate_stats.clear()
    _rate_stats.update({"http_429": 0, "recovered": 0, "failed": 0, "over_budget": 0,
                        "by_group": {}, "feeds_by_group": {},
                        "concurrency": RATE_LIMIT_CONCURRENCY})


def _reset_rate_stats() -> None:
    with _rate_lock:
        _reset_rate_stats_unlocked()


def _note_rate(key: str, group: str | None = None) -> None:
    with _rate_lock:
        if not _rate_stats:
            _reset_rate_stats_unlocked()
        _rate_stats[key] = int(_rate_stats.get(key, 0)) + 1
        if key == "http_429":
            g = group or "other"
            _rate_stats["by_group"][g] = int(_rate_stats["by_group"].get(g, 0)) + 1


def rate_limit_report() -> dict:
    """This run's 429s: how many feeds answered 429 (`http_429`, per group in
    `by_group`), how many of those the one retry recovered and how many
    still failed, and how many feeds a group's budget skipped."""
    with _rate_lock:
        if not _rate_stats:
            _reset_rate_stats_unlocked()
        out = dict(_rate_stats)
        out["by_group"] = dict(_rate_stats.get("by_group") or {})
        out["feeds_by_group"] = dict(_rate_stats.get("feeds_by_group") or {})
        return out


def _retry_wait(resp) -> float:
    """Seconds to wait before the one retry: the server's Retry-After (in
    seconds) when it gives one, capped, else the backoff."""
    try:
        ra = (getattr(resp, "headers", None) or {}).get("Retry-After")
        if ra is not None:
            return max(0.0, min(float(str(ra).strip()), RETRY_429_MAX_WAIT_S))
    except (TypeError, ValueError):
        pass
    return RETRY_429_BACKOFF_S


def _get_feed(rss_url: str):
    """GET a feed; a 429 is retried once after a backoff and counted."""
    resp = safe_get(rss_url, headers=HEADERS, timeout=FEED_TIMEOUT, allow_redirects=True)
    if getattr(resp, "status_code", 200) != 429:
        return resp
    group = rate_group(rss_url)
    _note_rate("http_429", group)
    _sleep(_retry_wait(resp))
    resp = safe_get(rss_url, headers=HEADERS, timeout=FEED_TIMEOUT, allow_redirects=True)
    _note_rate("failed" if getattr(resp, "status_code", 200) == 429 else "recovered")
    return resp


# Request headers
HEADERS = {
    "User-Agent": "VoidNews/1.0 (+https://github.com/aacrit/void--news)",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}


def _parse_published_date(entry: dict) -> str | None:
    """
    Extract and normalize the published date from an RSS entry.

    Returns:
        ISO 8601 string or None if no date found.
    """
    published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if published_parsed:
        try:
            dt = datetime(*published_parsed[:6], tzinfo=timezone.utc)
            return dt.isoformat()
        except (TypeError, ValueError):
            pass

    # Fallback: try the raw string fields
    raw = entry.get("published") or entry.get("updated")
    if raw:
        return raw

    return None


def _parse_entry(entry: dict, source: dict) -> dict:
    """
    Parse a single RSS feed entry into an article dict.

    Args:
        entry: A feedparser entry.
        source: The source dict (must have 'id' key).

    Returns:
        Dict with keys: title, url, summary, author, published_at, source_id
    """
    # Extract summary, preferring the 'summary' field, then 'description'
    summary = entry.get("summary") or entry.get("description") or ""
    # Strip HTML tags from summary (basic cleanup)
    if "<" in summary:
        from bs4 import BeautifulSoup
        summary = BeautifulSoup(summary, "html.parser").get_text(strip=True)

    # Strip photo credits and file photo prefixes from start of summary
    summary = _clean_summary(summary)

    # Truncate very long summaries
    if len(summary) > 1000:
        summary = summary[:997] + "..."

    return {
        "source_id": source.get("db_id") or source.get("id", ""),
        "source_slug": source.get("id", ""),
        "url": entry.get("link", ""),
        "title": entry.get("title", "Untitled"),
        "summary": summary,
        "author": entry.get("author"),
        "published_at": _parse_published_date(entry),
    }


def _fetch_single_feed(source: dict) -> tuple[list[dict], str]:
    """
    Fetch and parse a single RSS feed.

    Args:
        source: Source dict with at least 'id', 'rss_url', 'name'.

    Returns:
        Tuple of (articles, status):
            articles: List of parsed article dicts (empty on failure).
            status: 'ok', 'stale', or a failure cause (see FAILURE_CAUSES and
                    http_<code>), used to update sources.last_fetch_status and
                    consecutive_fetch_failures.
    """
    rss_url = source.get("rss_url")
    if not rss_url:
        return [], "other"

    try:
        # Fetch via SSRF-hardened session (handles redirects, auth, encoding
        # better than feedparser's raw fetch, and refuses to connect to
        # private/loopback/link-local/cloud-metadata addresses on any hop).
        resp = _get_feed(rss_url)
        resp.raise_for_status()

        # Parse the fetched content
        feed = feedparser.parse(resp.content)

        if feed.bozo and not feed.entries:
            # Try parsing as text if content parse failed
            feed = feedparser.parse(resp.text)

        if not feed.entries:
            print(f"  [warn] No entries in feed for {source.get('name', 'unknown')} ({rss_url})")
            # A well-formed feed with nothing in it is not a parse failure (an
            # empty `when:24h` Google News search is the common case).
            return [], ("empty" if feed.get("version") else "parse_error")

        articles = []
        skipped = 0
        stale = 0
        # Limit to the 30 most-recent entries per feed. RSS feeds are ordered
        # newest-first; entries beyond 30 are typically older than MAX_ARTICLE_AGE_DAYS
        # and will be filtered anyway. Capping here avoids downloading and parsing
        # large feeds (100-200 entries) that produce minimal net new articles.
        for entry in feed.entries[:30]:
            # --- Junk content filtering (before parse/scrape) ---
            url = entry.get("link", "")
            title = entry.get("title", "") or ""

            # A. Reject junk URLs (pagination, author pages, etc.)
            if url and any(p.search(url) for p in JUNK_URL_PATTERNS):
                skipped += 1
                continue

            # B. Reject junk titles
            if title and any(p.search(title) for p in JUNK_TITLE_PATTERNS):
                skipped += 1
                continue

            # C. Minimum title length
            if len(title.strip()) < MIN_TITLE_LENGTH:
                skipped += 1
                continue

            # D. Reject stale content (older than MAX_ARTICLE_AGE_DAYS)
            published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
            if published_parsed:
                try:
                    pub_dt = datetime(*published_parsed[:6], tzinfo=timezone.utc)
                    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_ARTICLE_AGE_DAYS)
                    if pub_dt < cutoff:
                        skipped += 1
                        stale += 1
                        continue
                except (TypeError, ValueError):
                    pass  # Can't parse date — don't filter, let it through

            article = _parse_entry(entry, source)
            if article["url"]:
                articles.append(article)

        if skipped:
            print(f"  [filter] {source.get('name', 'unknown')}: skipped {skipped} junk/stale entries")

        if not articles and stale and stale == len(feed.entries[:30]):
            return articles, "stale"
        return articles, "ok"

    except Exception as e:
        cause = classify_fetch_error(e)
        if cause == "timeout":
            print(f"  [timeout] {source.get('name', 'unknown')}: timed out after {FEED_TIMEOUT}s")
        else:
            print(f"  [{cause}] {source.get('name', 'unknown')}: {type(e).__name__}: {e}")
        return [], cause


def fetch_from_rss(sources: list[dict]) -> tuple[list[dict], list[dict]]:
    """
    Fetch articles from RSS feeds for multiple sources in parallel.

    Uses a ThreadPoolExecutor of MAX_WORKERS threads, and one of
    RATE_LIMIT_CONCURRENCY for each rate-limited host group (rate_group).
    Each feed has a FEED_TIMEOUT of 15 seconds; a 429 is retried once.

    Args:
        sources: List of source dicts. Each must have 'id', 'rss_url', 'name'.
            Sources without an 'rss_url' are skipped.

    Returns:
        Tuple of (articles, errors):
            - articles: List of article dicts ready for database insertion.
            - errors: List of error dicts with 'source', 'error', 'timestamp'.
    """
    all_articles = []
    errors = []
    sources_with_rss = [s for s in sources if s.get("rss_url")]

    # Dead-feed quarantine: skip sources with >=QUARANTINE_THRESHOLD consecutive
    # failures, except the seventh re-probed today (see reprobe_today). A
    # re-probed feed that answers resets to 0 and is back for good.
    quarantined: list[str] = []
    quarantined_src: list[dict] = []
    eligible: list[dict] = []
    for s in sources_with_rss:
        cff = s.get("consecutive_fetch_failures", 0) or 0
        if cff >= QUARANTINE_THRESHOLD:
            quarantined_src.append(s)
            continue
        eligible.append(s)
    reprobe = reprobe_today(quarantined_src)
    reprobe_ids = {id(s) for s in reprobe}
    for s in quarantined_src:
        if id(s) in reprobe_ids:
            eligible.append(s)
        else:
            quarantined.append(f"{s.get('name', '?')} "
                               f"({s.get('consecutive_fetch_failures', 0)} consecutive failures)")
    if reprobe:
        print(f"  [quarantine] Re-probing {len(reprobe)} of {len(quarantined_src)} "
              f"quarantined feed(s) this run (one in {REPROBE_DAYS}, by day)")

    if quarantined:
        print(f"  [quarantine] Skipping {len(quarantined)} dead feed(s):")
        for q in quarantined[:20]:  # cap log noise
            print(f"     quarantined: {q}")
        if len(quarantined) > 20:
            print(f"     ... and {len(quarantined) - 20} more")

    # A9: the rate-limited host groups fetch in pools of their own
    _reset_rate_stats()
    groups: dict[str | None, list[dict]] = {}
    for s in eligible:
        groups.setdefault(rate_group(s.get("rss_url")), []).append(s)
    with _rate_lock:
        _rate_stats["feeds_by_group"] = {g: len(v) for g, v in groups.items() if g}
    limited = ", ".join(f"{g} {len(v)} at {RATE_LIMIT_CONCURRENCY}" for g, v in groups.items() if g)
    print(f"Fetching RSS from {len(eligible)} sources ({MAX_WORKERS} workers"
          + (f"; rate-limited: {limited}" if limited else "") + ")...")

    # Collect per-source status to flush back to sources table in one batch
    # at the end. Maps source-id → 'ok' | failure-status string.
    status_by_source_id: dict[str, str] = {}

    def _budgeted(source: dict, started: float):
        if time.monotonic() - started > RATE_GROUP_BUDGET_S:
            _note_rate("over_budget")
            print(f"  [timeout] {source.get('name', 'unknown')}: not fetched, its host group "
                  f"ran past {RATE_GROUP_BUDGET_S:.0f}s")
            return [], "timeout"
        return _fetch_single_feed(source)

    with ExitStack() as stack:
        future_to_source = {}
        for g, members in groups.items():
            if g is None:
                ex = stack.enter_context(ThreadPoolExecutor(max_workers=MAX_WORKERS))
                for source in members:
                    future_to_source[ex.submit(_fetch_single_feed, source)] = source
            else:
                ex = stack.enter_context(ThreadPoolExecutor(max_workers=RATE_LIMIT_CONCURRENCY))
                t0 = time.monotonic()
                for source in members:
                    future_to_source[ex.submit(_budgeted, source, t0)] = source

        # as_completed raises TimeoutError during iteration if any futures
        # are still pending after the timeout. Catch it gracefully so one
        # hung feed doesn't crash the entire pipeline.
        #
        # Budget the GLOBAL timeout for the whole wave plan, not one feed:
        # ~1,000 feeds / 50 workers = ~20 waves x 15s worst case. The old
        # FEED_TIMEOUT*2 (30s) could fire on a routine slow-tail run,
        # stamping hundreds of healthy-but-pending feeds "timeout" and
        # marching them toward the 5-strike quarantine.
        _waves = -(-len(groups.get(None, [])) // MAX_WORKERS) if groups.get(None) else 1
        _global_timeout = max(120, FEED_TIMEOUT * (_waves + 2),
                              # a rate-limited group stops starting feeds at its budget;
                              # the last ones it started may each still retry once
                              RATE_GROUP_BUDGET_S + 2 * FEED_TIMEOUT + RETRY_429_MAX_WAIT_S + 30)
        try:
            for future in as_completed(future_to_source, timeout=_global_timeout):
                source = future_to_source[future]
                source_id = source.get("db_id") or source.get("id")
                try:
                    articles, status = future.result(timeout=FEED_TIMEOUT)
                    all_articles.extend(articles)
                    if source_id:
                        status_by_source_id[source_id] = status
                    if status in NON_FAILURE_STATUSES:
                        print(f"  [{status}] {source.get('name', 'unknown')}: {len(articles)} articles")
                except TimeoutError:
                    error_msg = f"Timeout after {FEED_TIMEOUT}s"
                    print(f"  [timeout] {source.get('name', 'unknown')}: {error_msg}")
                    if source_id:
                        status_by_source_id[source_id] = "timeout"
                    errors.append({
                        "source": source.get("name", "unknown"),
                        "error": error_msg,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
                except Exception as e:
                    error_msg = str(e)
                    print(f"  [error] {source.get('name', 'unknown')}: {error_msg}")
                    if source_id:
                        status_by_source_id[source_id] = "other"
                    errors.append({
                        "source": source.get("name", "unknown"),
                        "error": error_msg,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
        except TimeoutError:
            # Some futures still pending after global timeout — log and continue
            # with whatever articles we collected so far.
            pending = [(s.get("db_id") or s.get("id"), s.get("name", "?"))
                       for f, s in future_to_source.items() if not f.done()]
            print(f"  [warn] Global timeout: {len(pending)} feeds still pending, continuing with {len(all_articles)} articles")
            for sid, name in pending:
                if sid:
                    status_by_source_id[sid] = "timeout"
                errors.append({
                    "source": name,
                    "error": "Global fetch timeout — feed still pending",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })

    # Persist health counters. One UPDATE per source; small N relative to fetch
    # time. Silent on missing column (migration 051 not yet applied).
    class_by_source_id = {
        (s.get("db_id") or s.get("id")): feed_class(s.get("rss_url"))
        for s in eligible if (s.get("db_id") or s.get("id"))
    }
    _update_source_health(status_by_source_id, class_by_source_id)

    rl = rate_limit_report()
    if rl.get("http_429") or rl.get("over_budget"):
        print(f"  [rate-limit] {rl['http_429']} feed(s) answered 429 {rl['by_group']}: "
              f"{rl['recovered']} recovered on the one retry, {rl['failed']} still 429"
              + (f"; {rl['over_budget']} not fetched past a group budget" if rl.get("over_budget") else ""))
    print(f"RSS fetch complete: {len(all_articles)} articles from {len(eligible)} sources"
          f" ({len(quarantined)} quarantined)")
    return all_articles, errors


def held_classes(status_by_source_id: dict[str, str],
                 class_by_source_id: dict[str, str] | None) -> set[str]:
    """Feed classes where more than CLASS_OUTAGE_SHARE of this run's attempts
    failed. Nothing in such a class is incremented this run."""
    if not class_by_source_id:
        return set()
    tried: dict[str, int] = {}
    failed: dict[str, int] = {}
    for sid, st in status_by_source_id.items():
        cls = class_by_source_id.get(sid)
        if cls is None:
            continue
        tried[cls] = tried.get(cls, 0) + 1
        if st not in NON_FAILURE_STATUSES:
            failed[cls] = failed.get(cls, 0) + 1
    return {c for c, n in tried.items() if n and failed.get(c, 0) / n > CLASS_OUTAGE_SHARE}


def counts_toward_quarantine(status: str, cls: str | None, held: set[str]) -> bool:
    """True when this failure increments consecutive_fetch_failures."""
    if status in NON_FAILURE_STATUSES or is_transient(status):
        return False
    return cls not in held


def _update_source_health(status_by_source_id: dict[str, str],
                          class_by_source_id: dict[str, str] | None = None) -> None:
    """Persist consecutive_fetch_failures + last_fetch_status to the sources
    table. On a successful fetch the counter resets to 0. A failure always
    records its cause, but increments the counter only when it says something
    about the feed: not a transient cause (is_transient), and not in a feed
    class that mostly failed this run (held_classes). Silent + best-effort,
    never blocks pipeline progress.

    Requires migration 051 (source health columns). On a fresh environment
    without 051 the UPDATE will fail PGRST204 and we just skip.
    """
    if not status_by_source_id:
        return
    try:
        from utils.supabase_client import supabase
    except Exception:
        return

    now_iso = datetime.now(timezone.utc).isoformat()
    ok_ids = [sid for sid, st in status_by_source_id.items() if st == "ok"]
    stale_ids = [sid for sid, st in status_by_source_id.items() if st == "stale"]
    fail_items = [(sid, st) for sid, st in status_by_source_id.items()
                  if st not in NON_FAILURE_STATUSES]

    # Reset successful sources in one batch UPDATE
    if ok_ids:
        try:
            supabase.table("sources").update({
                "consecutive_fetch_failures": 0,
                "last_fetch_at": now_iso,
                "last_fetch_status": "ok",
            }).in_("id", ok_ids).execute()
        except Exception as e:
            err_l = str(e).lower()
            if "does not exist" in err_l or "schema cache" in err_l or "pgrst204" in err_l:
                return  # migration 051 not yet applied — silent skip
            print(f"  [warn] source-health update (ok batch) failed: {e}")
            return
    # A stale feed answered: the counter resets exactly as for ok, and the status
    # says why it brought nothing.
    if stale_ids:
        try:
            supabase.table("sources").update({
                "consecutive_fetch_failures": 0,
                "last_fetch_at": now_iso,
                "last_fetch_status": "stale",
            }).in_("id", stale_ids).execute()
        except Exception as e:
            print(f"  [warn] source-health update (stale batch) failed: {e}")

    held = held_classes(status_by_source_id, class_by_source_id)
    for cls in sorted(held):
        print(f"  [quarantine] over {CLASS_OUTAGE_SHARE:.0%} of {cls} feeds failed this run: "
              f"an outage, not {cls} feeds dying; no {cls} failure counts toward quarantine")
    n_transient = sum(1 for _, st in fail_items if is_transient(st))
    if n_transient:
        print(f"  [quarantine] {n_transient} transient failure(s) (429, 5xx, timeout, "
              f"connection) recorded without counting toward quarantine")

    # Failures need per-row read-modify-write to increment the counter
    if fail_items:
        try:
            existing = supabase.table("sources").select(
                "id,consecutive_fetch_failures"
            ).in_("id", [s for s, _ in fail_items]).execute()
            cff_map = {r["id"]: (r.get("consecutive_fetch_failures") or 0)
                       for r in (existing.data or [])}
            for sid, st in fail_items:
                cls = (class_by_source_id or {}).get(sid)
                new_cff = cff_map.get(sid, 0) + (
                    1 if counts_toward_quarantine(st, cls, held) else 0)
                try:
                    supabase.table("sources").update({
                        "consecutive_fetch_failures": new_cff,
                        "last_fetch_at": now_iso,
                        "last_fetch_status": st,
                    }).eq("id", sid).execute()
                    if new_cff == QUARANTINE_THRESHOLD and new_cff > cff_map.get(sid, 0):
                        print(f"  [quarantine] source {sid[:8]} hit threshold ({new_cff} consecutive failures) — will be skipped next run")
                except Exception:
                    pass
        except Exception as e:
            err_l = str(e).lower()
            if "does not exist" in err_l or "schema cache" in err_l or "pgrst204" in err_l:
                return  # migration 051 not yet applied
            print(f"  [warn] source-health update (fail batch) failed: {e}")
