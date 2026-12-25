#!/usr/bin/env python3
"""Every quarantined feed carries the cause of its failures (P2-6, rev 85).

260 of 1,061 sources were quarantined on 2026-10-01 under statuses that could
not tell a 429 rate limit from a 403 block from a dead URL ("http_4xx"), an SSL
failure from a refused connection ("other"), or an empty Google News search
from a broken feed ("parse_error"). The fetcher now records a named cause on
every failure, and `scripts/roster/quarantine_report.py` counts them.

Asserts, with no network:
  - each failure class maps to its cause (planted exceptions and planted feeds);
  - every status the fetcher can write is one the report recognises;
  - the health update writes a cause on every failure, so a feed that crosses
    the threshold is quarantined WITH its cause, on the real schema;
  - the report counts per cause and fails on a quarantined row with none;
  - nothing here, or in the report, releases a quarantined feed;
  - a transient failure (429, 5xx, timeout, connection) and a class-wide
    outage count toward no feed's quarantine, and one seventh of the
    quarantined feeds are re-probed each run (2026-12-16, audit F-11, F-12).
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import sqlite3
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
_tmp = tempfile.mkdtemp(prefix="void-quarantine-")
DB = os.path.join(_tmp, "state.db")
os.environ["VOID_SQLITE_PATH"] = DB
_c = sqlite3.connect(DB)
_c.executescript((ROOT / "migration" / "schema_pipeline.sql").read_text(encoding="utf-8"))
_c.close()
sys.path.insert(0, str(ROOT / "pipeline"))

import requests  # noqa: E402
from fetchers import rss_fetcher as rf  # noqa: E402
from utils.safe_requests import BlockedAddressError  # noqa: E402

failures: list[str] = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(name)


# --- 1. Exceptions map to causes -----------------------------------------------
def http_error(code):
    resp = requests.Response()
    resp.status_code = code
    return requests.exceptions.HTTPError(response=resp)


PLANTED = [
    (requests.exceptions.ReadTimeout(), "timeout"),
    (http_error(429), "http_429"),
    (http_error(403), "http_403"),
    (http_error(503), "http_503"),
    (requests.exceptions.SSLError("certificate verify failed"), "ssl"),
    (requests.exceptions.ConnectionError("Max retries exceeded ([SSL: WRONG_VERSION_NUMBER])"), "ssl"),
    (requests.exceptions.ConnectionError("Temporary failure in name resolution"), "dns"),
    (requests.exceptions.ConnectionError("Connection refused"), "connection"),
    (BlockedAddressError("DNS resolution failed for x.example: gaierror"), "dns"),
    (BlockedAddressError("Blocked IP literal: 169.254.169.254"), "blocked"),
    (ValueError("boom"), "other"),
]
for exc, want in PLANTED:
    got = rf.classify_fetch_error(exc)
    check(f"{type(exc).__name__} -> {want}", got == want, got)
    check(f"'{got}' is a status the report recognises", rf.is_known_status(got))

# --- 2. Planted feeds ------------------------------------------------------------
class _Resp:
    def __init__(self, body: bytes, code: int = 200):
        self.content = body
        self.text = body.decode("utf-8", "replace")
        self.status_code = code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise http_error(self.status_code)


def feed(items: str) -> bytes:
    return (f'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
            f'<link>https://x.example/</link><description>d</description>{items}'
            f'</channel></rss>').encode()


OLD = time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(time.time() - 40 * 86400))
NEW = time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(time.time() - 3600))
CASES = [
    ("a well-formed feed with no entries is 'empty', not a parse error", _Resp(feed("")), "empty"),
    ("an HTML page is a parse error", _Resp(b"<html><body>Not a feed</body></html>"), "parse_error"),
    ("a feed whose every entry is past the age limit is 'stale'",
     _Resp(feed(f"<item><title>An old story about the harbour</title><link>https://x.example/a</link>"
                f"<pubDate>{OLD}</pubDate></item>")), "stale"),
    ("a live feed is 'ok'",
     _Resp(feed(f"<item><title>A new story about the harbour</title><link>https://x.example/b</link>"
                f"<pubDate>{NEW}</pubDate></item>")), "ok"),
    ("a 429 keeps its code", _Resp(b"", 429), "http_429"),
]
_real = rf.safe_get
rf._sleep = lambda s: None     # the 429 case retries once; no real wait here
for name, resp, want in CASES:
    rf.safe_get = lambda *a, _r=resp, **k: _r
    try:
        _, status = rf._fetch_single_feed({"name": "X", "rss_url": "https://x.example/rss", "id": "x"})
    finally:
        rf.safe_get = _real
    check(name, status == want, status)
rf._sleep = time.sleep
check("'stale' is not a failure (it resets the counter like ok)",
      "stale" in rf.NON_FAILURE_STATUSES and "stale" not in rf.FAILURE_CAUSES)
check("the retired coarse statuses are not written any more",
      not any(s in (ROOT / "pipeline" / "fetchers" / "rss_fetcher.py").read_text(encoding="utf-8")
              for s in ('"http_4xx"', '"http_5xx"')))

# --- 2b. Rate limits: four at a time to the limited hosts, one retry on 429 (A9) --
# 2026-12-20..24: news.google.com answered 429 to 0 to 14 feeds a run and the
# TownNews/BLOX /search/ feeds (Lee papers and others on the CMS) to 1 to 3
# more, with 50 workers and no retry.
import threading  # noqa: E402

TOWN = "https://omaha.com/search/?f=rss&t=article&l=50&s=start_time&sd=desc&k%5B%5D=%23topstory"
check("news.google.com feeds are one rate-limited group",
      rf.rate_group("https://news.google.com/rss/search?q=site:goerie.com+when:24h") == "google_news")
check("the TownNews /search/?f=rss feeds are another", rf.rate_group(TOWN) == "townnews_search"
      and rf.rate_group("https://journalstar.com/search/?f=rss&t=article") == "townnews_search")
check("any other feed is not rate-limited, a host named in a query string included",
      rf.rate_group("https://x.example/rss") is None
      and rf.rate_group("https://x.example/feed?u=news.google.com") is None
      and rf.rate_group("https://search.cnbc.com/rs/search/combinedcms/view.xml?id=1") is None
      and rf.rate_group(None) is None)
check("at most four concurrent requests to a limited group", rf.RATE_LIMIT_CONCURRENCY == 4)

_LIVE = feed(f"<item><title>A new story about the harbour</title><link>https://x.example/c</link>"
             f"<pubDate>{NEW}</pubDate></item>")


def _seq(*resps):
    it = iter(resps)
    calls = []

    def get(*a, **k):
        calls.append(a[0] if a else k.get("url"))
        return next(it)
    return get, calls


_waits: list[float] = []
_real_sleep = rf._sleep
rf._sleep = lambda s: _waits.append(s)
try:
    rf._reset_rate_stats()
    rf.safe_get, calls = _seq(_Resp(b"", 429), _Resp(_LIVE))
    _, status = rf._fetch_single_feed({"name": "G", "rss_url": "https://news.google.com/rss/search?q=x", "id": "g"})
    rep = rf.rate_limit_report()
    check("a 429 is retried once after the backoff, and the retry's feed is read",
          status == "ok" and len(calls) == 2 and _waits == [rf.RETRY_429_BACKOFF_S], f"{status} {calls} {_waits}")
    check("the run counts it: one 429, recovered, in its group",
          rep["http_429"] == 1 and rep["recovered"] == 1 and rep["failed"] == 0
          and rep["by_group"] == {"google_news": 1}, str(rep))
    _waits.clear()
    r429 = _Resp(b"", 429)
    r429.headers = {"Retry-After": "120"}
    rf.safe_get, calls = _seq(r429, _Resp(b"", 429))
    _, status = rf._fetch_single_feed({"name": "T", "rss_url": TOWN, "id": "t"})
    rep = rf.rate_limit_report()
    check("a second 429 is the feed's status; there is no third request",
          status == "http_429" and len(calls) == 2, f"{status} {calls}")
    check("a Retry-After is honoured, capped", _waits == [rf.RETRY_429_MAX_WAIT_S], str(_waits))
    check("and it is counted as failed after the retry",
          rep["http_429"] == 2 and rep["failed"] == 1 and rep["by_group"].get("townnews_search") == 1, str(rep))
    _waits.clear()
    rf.safe_get, calls = _seq(_Resp(b"", 503))
    _, status = rf._fetch_single_feed({"name": "X", "rss_url": "https://x.example/rss", "id": "x"})
    check("a 503 is not retried here (it is transient for quarantine, not a rate limit)",
          status == "http_503" and len(calls) == 1 and not _waits, f"{status} {calls}")
finally:
    rf.safe_get = _real
    rf._sleep = _real_sleep

_active: dict = {}
_peak: dict = {}
_lock = threading.Lock()


def _slow_fetch(src):
    g = rf.rate_group(src["rss_url"]) or "direct"
    with _lock:
        _active[g] = _active.get(g, 0) + 1
        _peak[g] = max(_peak.get(g, 0), _active[g])
    time.sleep(0.05)
    with _lock:
        _active[g] -= 1
    return [], "ok"


_real_single, _real_health = rf._fetch_single_feed, rf._update_source_health
rf._fetch_single_feed = _slow_fetch
rf._update_source_health = lambda *a, **k: None
try:
    srcs = ([{"id": f"gn{i}", "name": f"gn{i}", "rss_url": f"https://news.google.com/rss/search?q=site:s{i}.example",
              "consecutive_fetch_failures": 0} for i in range(16)]
            + [{"id": f"tn{i}", "name": f"tn{i}", "rss_url": TOWN + f"&n={i}", "consecutive_fetch_failures": 0}
               for i in range(8)]
            + [{"id": f"d{i}", "name": f"d{i}", "rss_url": f"https://d{i}.example/rss", "consecutive_fetch_failures": 0}
               for i in range(30)])
    t0 = time.monotonic()
    rf.fetch_from_rss(srcs)
    took = time.monotonic() - t0
    rep = rf.rate_limit_report()
    check("no more than four Google News requests are ever in flight",
          0 < _peak.get("google_news", 0) <= 4, str(_peak))
    check("nor four TownNews requests", 0 < _peak.get("townnews_search", 0) <= 4, str(_peak))
    check("the limited groups never hold the main pool's workers: direct feeds run wide",
          _peak.get("direct", 0) > 4, str(_peak))
    check("the groups run beside each other, not one after another",
          took < 0.05 * (16 / 4 + 8 / 4 + 1), f"{took:.2f}s")
    check("the run reports how many feeds each limited group fetched",
          rep.get("feeds_by_group") == {"google_news": 16, "townnews_search": 8}, str(rep))
    _budget = rf.RATE_GROUP_BUDGET_S
    rf.RATE_GROUP_BUDGET_S = -1.0
    _seen: list[str] = []
    rf._fetch_single_feed = lambda src: (_seen.append(src["id"]) or ([], "ok"))
    try:
        rf.fetch_from_rss(srcs[:3] + srcs[-2:])
    finally:
        rf.RATE_GROUP_BUDGET_S = _budget
    rep = rf.rate_limit_report()
    check("a limited group past its budget fetches nothing more, and says so",
          set(_seen) == {"d28", "d29"}, str(_seen))
    check("those feeds are counted, and their status is the transient 'timeout'",
          rep["over_budget"] == 3 and rf.is_transient("timeout"), str(rep))
finally:
    rf._fetch_single_feed, rf._update_source_health = _real_single, _real_health

# --- 3. The health update quarantines with a cause, on the real schema -----------
from utils.supabase_client import supabase  # noqa: E402

def _add_source(sid, cff, rss="https://x.example/rss"):
    supabase.table("sources").insert({
        "id": sid, "slug": sid, "name": sid, "url": "https://x.example", "tier": "independent",
        "country": "US", "type": "commercial", "rss_url": rss,
        "consecutive_fetch_failures": cff}).execute()


def _rows():
    return {r["id"]: r for r in supabase.table("sources").select(
        "id,consecutive_fetch_failures,last_fetch_status").execute().data}


for sid, cff in (("s-dead", 4), ("s-ok", 4), ("s-stale", 2), ("s-ssl", 0), ("s-rate", 4),
                 ("s-5xx", 4), ("s-time", 4), ("s-conn", 4)):
    _add_source(sid, cff)
rf._update_source_health({"s-dead": "http_404", "s-ok": "ok", "s-stale": "stale", "s-ssl": "ssl",
                          "s-rate": "http_429", "s-5xx": "http_503", "s-time": "timeout",
                          "s-conn": "connection"})
rows = _rows()
check("a fifth failure quarantines the feed and records why",
      rows["s-dead"]["consecutive_fetch_failures"] == rf.QUARANTINE_THRESHOLD
      and rows["s-dead"]["last_fetch_status"] == "http_404", str(rows["s-dead"]))
# 2026-12-16 (pipeline audit F-11): every Google News request answered 503 on
# three days in two weeks; counted, five such days quarantine ~225 outlets.
for sid, st in (("s-rate", "http_429"), ("s-5xx", "http_503"), ("s-time", "timeout"),
                ("s-conn", "connection")):
    check(f"a transient {st} records its cause and does not count toward quarantine",
          rows[sid]["consecutive_fetch_failures"] == 4 and rows[sid]["last_fetch_status"] == st,
          str(rows[sid]))
check("401, 403, 404, TLS, DNS, empty and parse errors still count",
      not any(rf.is_transient(x) for x in ("http_401", "http_403", "http_404", "http_410",
                                           "ssl", "dns", "empty", "parse_error", "blocked"))
      and all(rf.is_transient(x) for x in ("http_429", "http_500", "http_503", "http_599",
                                           "timeout", "connection")))
check("a failure below the threshold records its cause too", rows["s-ssl"]["last_fetch_status"] == "ssl")
check("ok resets the counter", rows["s-ok"]["consecutive_fetch_failures"] == 0)
check("stale resets the counter and says stale",
      rows["s-stale"]["consecutive_fetch_failures"] == 0 and rows["s-stale"]["last_fetch_status"] == "stale")

# --- 3b. A class-wide outage counts against no feed in that class ---------------
GN = "https://news.google.com/rss/search?q=site:x.example"
for i in range(4):
    _add_source(f"gn-{i}", 4, GN)
for i in range(3):
    _add_source(f"dx-{i}", 1)
status = {"gn-0": "empty", "gn-1": "parse_error", "gn-2": "http_404", "gn-3": "ok",
          "dx-0": "parse_error", "dx-1": "ok", "dx-2": "ok"}
classes = {k: rf.feed_class(GN if k.startswith("gn") else "https://x.example/rss") for k in status}
check("held_classes names a class over half failed, and only that one",
      rf.held_classes(status, classes) == {"google_news"}, str(rf.held_classes(status, classes)))
rf._update_source_health(status, classes)
rows = _rows()
check("when over half of Google News fails in one run, no Google News feed is incremented",
      all(rows[f"gn-{i}"]["consecutive_fetch_failures"] == 4 for i in range(3))
      and rows["gn-2"]["last_fetch_status"] == "http_404", str({k: rows[k] for k in rows if k.startswith("gn")}))
check("a Google News feed that answered still resets", rows["gn-3"]["consecutive_fetch_failures"] == 0)
check("the other class is counted as usual",
      rows["dx-0"]["consecutive_fetch_failures"] == 2, str(rows["dx-0"]))
check("exactly half failing is not an outage",
      rf.held_classes({"a": "empty", "b": "ok"}, {"a": "direct", "b": "direct"}) == set())

# --- 3c. One seventh of the quarantined feeds are re-probed each run -------------
pool = [{"id": f"q{i:03d}", "name": f"q{i}", "rss_url": "https://x.example/rss",
         "consecutive_fetch_failures": 9} for i in range(140)]
days = [rf.reprobe_today(pool, day=739000 + d) for d in range(rf.REPROBE_DAYS)]
seen = [s["id"] for d in days for s in d]
check("every quarantined feed is re-probed exactly once in seven days",
      sorted(seen) == sorted(s["id"] for s in pool), f"{len(seen)} probes, {len(set(seen))} distinct")
check("about one seventh a day", all(5 <= len(d) <= 40 for d in days), str([len(d) for d in days]))
check("the rotation is deterministic for a day",
      [s["id"] for s in rf.reprobe_today(pool, day=739003)] == [s["id"] for s in days[3]])
check("the rotation moves with the day", days[0] != days[1])

_fetched = []
_real_single, _real_health = rf._fetch_single_feed, rf._update_source_health
rf._fetch_single_feed = lambda src: (_fetched.append(src["id"]) or ([], "ok"))
rf._update_source_health = lambda *a, **k: None
try:
    live = [{"id": "live", "name": "live", "rss_url": "https://x.example/rss",
             "consecutive_fetch_failures": 0}]
    rf.fetch_from_rss(live + pool)
finally:
    rf._fetch_single_feed, rf._update_source_health = _real_single, _real_health
today = {s["id"] for s in rf.reprobe_today(pool)}
check("fetch_from_rss fetches today's re-probe set and skips the other quarantined feeds",
      set(_fetched) == today | {"live"}, f"{len(_fetched)} fetched, {len(today)} due")

# --- 4. The report ------------------------------------------------------------------
spec = importlib.util.spec_from_file_location("quarantine_report", ROOT / "scripts" / "roster" / "quarantine_report.py")
qr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qr)
check("the report reads the fetcher's threshold and causes",
      qr.THRESHOLD == rf.QUARANTINE_THRESHOLD and tuple(qr.FAILURE_CAUSES) == tuple(rf.FAILURE_CAUSES))
conn = sqlite3.connect(DB)
for sid, cff, st in (("q-legacy", 16, "http_4xx"), ("q-empty", 6, "empty"), ("q-none", 9, None)):
    conn.execute("insert into sources(id, slug, name, url, tier, country, type, rss_url, "
                 "consecutive_fetch_failures, last_fetch_status, last_fetch_at) "
                 "values (?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, sid, sid, "https://x.example", "independent", "US", "commercial",
                  "https://news.google.com/rss/search?q=site:x" if sid == "q-empty" else "https://x.example/rss",
                  cff, st, "2026-09-06T11:00:00+00:00"))
conn.commit()
rep = qr.report(conn, [{"id": "q-empty", "rss_url": "https://x.example/new.xml"}])
check("the report counts per cause",
      rep["by_cause"].get("http_404") == 1 and rep["by_cause"].get("empty") == 1, str(rep["by_cause"]))
check("a pre-rev-85 status is named as legacy, not guessed",
      rep["by_cause"].get("legacy: http 4xx, code not recorded") == 1)
check("a quarantined row with no cause is listed as unrecorded", rep["unrecorded"] == ["q-none"])
check("a feed whose roster URL changed since is flagged", rep["url_changed_since"] == ["q-empty"])
check("Google News feeds are told apart", rep["by_feed_class"].get("google_news") == 1)
rc = os.system(f'"{sys.executable}" "{ROOT / "scripts" / "roster" / "quarantine_report.py"}" '
               f'--db "{DB}" > /dev/null 2>&1')
check("the script exits non-zero while a quarantined row has no cause", rc != 0)
conn.execute("update sources set last_fetch_status='timeout' where id='q-none'")
conn.commit()
check("and zero once every quarantined row carries one", qr.report(conn)["unrecorded"] == [])
before = conn.execute("select sum(consecutive_fetch_failures) from sources").fetchone()[0]
qr.report(conn)
check("the report releases nothing", conn.execute(
    "select sum(consecutive_fetch_failures) from sources").fetchone()[0] == before)
src = (ROOT / "scripts" / "roster" / "quarantine_report.py").read_text(encoding="utf-8")
check("the report never writes to the DB", not any(w in src.lower() for w in ("update sources", "insert into", "delete from")))

if failures:
    print(f"\nFAIL  {len(failures)} quarantine-cause check(s)")
    sys.exit(1)
print("\nPASS  every quarantined feed says why, an outage quarantines nothing, and only a feed that answers is released")
