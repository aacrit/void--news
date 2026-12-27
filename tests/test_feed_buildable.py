#!/usr/bin/env python3
"""A feed the front page cannot render must not reach main.

WHAT HAPPENED. `pipeline.yml` commits `frontend/build-data` and
`frontend/public/data` STRAIGHT TO MAIN, with no build behind it. On
2026-09-22 a run emitted a feed carrying 14 clusters with a real summary where
the previous day's had 35, almost certainly the Gemini 20-requests-per-day cap
biting mid-run. `serverFeed.ts` refuses to render a front page under
`FEED_MIN_DISPLAYABLE` and throws, by design (P0, 2026-08-11), so:

  - the Cloudflare build failed and the site froze on the previous day's data;
  - `auto-merge-claude.yml`'s build-check failed on every branch, because every
    branch inherits main's data, so THIRTY unrelated commits were blocked
    behind a pipeline run;
  - and nothing said so. The pipeline reported success.

The guard that would have caught it already existed. It just ran on the deploy
and on the branches, which is everywhere except the job that writes the file.

WHAT THIS ASSERTS: the same predicate `serverFeed.ts` applies, against the
emitted feed, before `git add`. A run that cannot fill the front page fails
loudly and leaves the last good data in place, which is a bad day rather than a
frozen site.

Deliberately NOT a summary-quality check. It asks only the question the front
page asks, from the one source of truth (`frontend/config/feed.json`), so the
two can never drift into disagreeing about what "displayable" means.

    python3 tests/test_feed_buildable.py [path/to/feed.json]
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
FEED = ROOT / "frontend" / "build-data" / "feed.json"
CONFIG = ROOT / "frontend" / "config" / "feed.json"

#: `mapClustersToStories` drops a cluster under this many sources before the
#: count is taken, so the predicate here has to match.
MIN_SOURCES = 3


def displayable(cluster: dict) -> bool:
    """The predicate `clusterHasRealSummary` + the source floor apply.

    A cluster with no `summary_tier` carries raw lead text rather than a written
    summary. Those are what the 2026-09-22 feed was full of: 21 of its 35 had a
    summary field of 130 to 420 characters against a real summary's ~2,000.
    """
    if (cluster.get("source_count") or 0) < MIN_SOURCES:
        return False
    return bool((cluster.get("summary_tier") or "").strip())


#: Every file the data commit stages. GitHub refuses a push carrying a file
#: over 100 MB (GH001), which would refuse the WHOLE data commit and ship no
#: edition, and it warns on every push over 50 MB. archive.json was 61.5 MB on
#: 2026-12-16 and growing ~0.48 MB a day (pipeline audit F-1, 2026-12-16).
DATA_DIRS = (ROOT / "frontend" / "build-data", ROOT / "frontend" / "public" / "data")
SIZE_FAIL_MB = 90
SIZE_WARN_MB = 50


def size_problems(dirs=DATA_DIRS, fail_mb: int = SIZE_FAIL_MB,
                  warn_mb: int = SIZE_WARN_MB) -> tuple[list[str], list[str]]:
    """(failures, warnings): files over `fail_mb` and over `warn_mb` (MB = 10^6)."""
    fails, warns = [], []
    for d in dirs:
        d = pathlib.Path(d)
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if not f.is_file():
                continue
            mb = f.stat().st_size / 1e6
            where = f.relative_to(ROOT) if ROOT in f.parents else f
            line = f"{where}: {mb:.1f} MB"
            if mb > fail_mb:
                fails.append(line)
            elif mb > warn_mb:
                warns.append(line)
    return fails, warns


def _size_gate_self_test() -> bool:
    """The size gate, against planted sparse files: 91 MB fails, 51 MB warns."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td) / "data"
        t.mkdir()
        for name, mb in (("big.json", 91), ("mid.json", 51), ("small.json", 1)):
            with open(t / name, "wb") as fh:
                fh.truncate(int(mb * 1e6))
        fails, warns = size_problems([t])
    return (len(fails) == 1 and "big.json" in fails[0]
            and len(warns) == 1 and "mid.json" in warns[0])


def size_gate() -> int:
    if not _size_gate_self_test():
        print("FAIL  the file-size gate does not catch a planted 91 MB file")
        return 1
    fails, warns = size_problems()
    for w in warns:
        print(f"WARN  {w} is over {SIZE_WARN_MB} MB (GitHub warns on push; "
              f"refuses over 100 MB)")
    if fails:
        for f in fails:
            print(f"FAIL  {f} is over {SIZE_FAIL_MB} MB")
        print(f"      GitHub refuses any file over 100 MB, which would refuse the whole\n"
              f"      data commit and ship no edition. Shard the file before it gets there.")
        return 1
    print(f"PASS  no data file over {SIZE_FAIL_MB} MB ({len(warns)} over {SIZE_WARN_MB} MB)")
    return 0


# ---------------------------------------------------------------------------
# The printed archive's shards (CEO 2026-12-27)
# ---------------------------------------------------------------------------
# archive.json was one array, 57 MB on 2026-12-27 and growing ~0.4 MB a day
# toward the 100 MB file limit above. It is monthly shards now, written and
# read by ONE module per language (pipeline/utils/archive_store.py,
# frontend/app/lib/archiveStore.ts). The gate holds what makes the split safe:
# no shard near the limit, no second copy beside it, an index that names
# exactly the shards on disk, every row in the month its printed_on names,
# ids unique across the whole archive, and the shards reading back in order.

ARCHIVE_SHARD_MAX_MB = 40
BUILD_DATA = ROOT / "frontend" / "build-data"


def _archive_store():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from pipeline.utils import archive_store
    return archive_store


def _archive_gate_self_test() -> list[str]:
    """Each planted defect is caught, and an honest tree round-trips. Returns
    what failed, empty when the gate works."""
    import tempfile
    store = _archive_store()
    bad: list[str] = []
    rows = [{"id": "d1", "printed_on": "2026-12-02", "t": "é"},
            {"id": "d0", "printed_on": "2026-12-01"},
            {"id": "n1", "printed_on": "2026-11-30"},
            {"id": "x1", "printed_on": None},
            # Out of month order on purpose: the index must keep it.
            {"id": "d2", "printed_on": "2026-12-03"}]
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td)
        (t / store.LEGACY_NAME).write_text(json.dumps(rows[:1]))
        if store.load_archive(t) != rows[:1]:
            bad.append("the legacy archive.json is not read when no shard directory exists")
        store.write_archive(t, rows + [{"id": "o1", "printed_on": "2026-10-09"}])
        store.write_archive(t, rows)
        if store.load_archive(t) != rows:
            bad.append("the shards do not read back as the rows written, in order")
        if (t / store.LEGACY_NAME).exists():
            bad.append("the writer left archive.json beside the shards")
        if (store.shard_dir(t) / "2026-10.json").exists():
            bad.append("the writer left a shard that no longer holds a row")
        names = sorted(f.name for f in store.shard_files(t))
        if names != ["2026-11.json", "2026-12.json", "undated.json"]:
            bad.append(f"unexpected shard names {names}")
        if (store.shard_dir(t) / "2026-12.json").read_text(encoding="utf-8") != \
                json.dumps([rows[0], rows[1], rows[4]], ensure_ascii=False):
            bad.append("a shard is not in the exporter's compact format")
        if store.layout_problems(t):
            bad.append(f"an honest tree fails: {store.layout_problems(t)}")
        if not store.layout_problems(t, max_mb=1e-6):
            bad.append("a shard over the size cap passes")
        d = store.shard_dir(t)
        (t / store.LEGACY_NAME).write_text("[]")
        if not any("archive.json" in x for x in store.layout_problems(t)):
            bad.append("archive.json beside the shards passes")
        (t / store.LEGACY_NAME).unlink()
        nov = d / "2026-11.json"
        honest = nov.read_text(encoding="utf-8")
        nov.write_text(json.dumps([{"id": "n1", "printed_on": "2026-12-30"}]))
        if not any("outside its month" in x for x in store.layout_problems(t)):
            bad.append("a row in the wrong month's shard passes")
        nov.write_text(json.dumps([{"id": "d1", "printed_on": "2026-11-30"}]))
        if not any("appear twice" in x for x in store.layout_problems(t)):
            bad.append("a duplicate id across shards passes")
        nov.write_text(json.dumps([]))
        if not any("does not read back" in x for x in store.layout_problems(t)):
            bad.append("a shard short of its index passes")
        nov.write_text(honest)
        (d / "2026-09.json").write_text("[]")
        if not any("not in the index" in x for x in store.layout_problems(t)):
            bad.append("a shard the index does not name passes")
    return bad


def archive_gate(build_dir: pathlib.Path = BUILD_DATA) -> int:
    broken = _archive_gate_self_test()
    if broken:
        for b in broken:
            print(f"FAIL  archive gate self-test: {b}")
        return 1
    store = _archive_store()
    problems = store.layout_problems(build_dir, max_mb=ARCHIVE_SHARD_MAX_MB)
    for p in problems:
        print(f"FAIL  archive: {p}")
    if problems:
        return 1
    sizes = [f.stat().st_size / 1e6 for f in store.shard_files(build_dir)]
    print(f"PASS  archive: {len(sizes)} shard(s), largest {max(sizes, default=0):.1f} MB "
          f"(cap {ARCHIVE_SHARD_MAX_MB} MB), ids unique, every row in its month")
    return 0


# ---------------------------------------------------------------------------
# Rule-based cards (CEO 2026-12-17)
# ---------------------------------------------------------------------------
# When the summary quota ran out, the floor printed source sentences verbatim
# as Void's summary (cluster 0f05aef4, rank 15; 13 such cards in the twenty in
# 30 days). Now a rule-based card (a) ranks after every written card, so it
# enters the twenty only when fewer than twenty written cards exist, and (b)
# prints as an attributed excerpt: one sentence, at most 30 words, the outlet
# named, carried as `summary_kind: "excerpt"` + `excerpt_outlet`; or headline
# only (`summary_kind: "headline_only"`, no summary). The order is set in ONE
# place (pipeline/utils/display_window.py `written_first`, step 8d.7) and the
# shape at export (pipeline/editorial/excerpt.py `normalize_card`). This gate
# reads what is about to be committed.

RULE_BASED = "rule_based"
EXCERPT_MAX_WORDS = 30


def _rule_based(c: dict) -> bool:
    return (c.get("summary_tier") or "").strip() == RULE_BASED


def excerpt_problems(clusters: list[dict], twenty: int) -> list[str]:
    """Every breach of the rule among the displayed cards, as readable lines."""
    shown = [c for c in clusters if displayable(c)]
    out: list[str] = []
    for i, c in enumerate(shown[:twenty], 1):
        tag = f"#{i} {str(c.get('id'))[:8]} \"{(c.get('title') or '')[:50]}\""
        kind = c.get("summary_kind")
        if not _rule_based(c):
            if kind or c.get("excerpt_outlet"):
                out.append(f"{tag}: a written card marked summary_kind={kind!r}")
            continue
        # Within the twenty, as decided. Below it the export also carries
        # non-candidates (never examined by Stage 2, so 8d.7 deliberately does
        # not lift them over a rule-based survivor); judging those would hold
        # an edition for keeping the "displayed is examined" invariant.
        later = [j for j, d in enumerate(shown[i:twenty], i + 1) if not _rule_based(d)]
        if later:
            out.append(f"{tag}: rule-based, ranked above {len(later)} written "
                       f"card(s) (first at #{later[0]})")
        summary = (c.get("summary") or "").strip()
        outlet = (c.get("excerpt_outlet") or "").strip()
        if kind == "excerpt":
            n = len(summary.split())
            if not summary:
                out.append(f"{tag}: an excerpt with no sentence")
            if n > EXCERPT_MAX_WORDS:
                out.append(f"{tag}: an excerpt of {n} words (max {EXCERPT_MAX_WORDS})")
            if not outlet:
                out.append(f"{tag}: an excerpt with no outlet named")
        elif kind == "headline_only":
            if summary:
                out.append(f"{tag}: headline only, yet a summary is printed")
        else:
            out.append(f"{tag}: rule-based text with summary_kind={kind!r}, "
                       f"which prints a source's prose as Void's summary")
    return out


def _excerpt_gate_self_test() -> bool:
    """Each planted defect is caught, and the honest fill is not."""
    def card(cid, tier, **kw):
        c = {"id": cid, "title": f"Story {cid}", "source_count": 5,
             "summary_tier": tier, "summary": "Void's own summary."}
        c.update(kw)
        return c

    ex = dict(summary="The ministry said 40 people were evacuated from the "
                      "flooded district overnight, and schools will stay shut.",
              summary_kind="excerpt", excerpt_outlet="Reuters")
    written = [card(f"w{i}", "flash") for i in range(3)]
    honest = written + [card("r1", RULE_BASED, **ex),
                        card("r2", RULE_BASED, summary="", summary_kind="headline_only")]
    if excerpt_problems(honest, 5):
        return False
    planted = {
        "above a written card": written[:1] + [card("r1", RULE_BASED, **ex)] + written[1:],
        "no outlet": written + [card("r1", RULE_BASED, **{**ex, "excerpt_outlet": ""})],
        "over 30 words": written + [card("r1", RULE_BASED, **{
            **ex, "summary": " ".join(["word"] * 31) + "."})],
        "prose in Void's voice": written + [card("r1", RULE_BASED)],
        "headline only with text": written + [card("r1", RULE_BASED, summary_kind="headline_only")],
        "written card marked excerpt": [card("w0", "flash", summary_kind="excerpt",
                                             excerpt_outlet="AP")],
    }
    return all(excerpt_problems(rows, 5) for rows in planted.values())


def excerpt_gate(clusters: list[dict], twenty: int) -> int:
    if not _excerpt_gate_self_test():
        print("FAIL  the rule-based card gate misses a planted defect")
        return 1
    problems = excerpt_problems(clusters, twenty)
    rb = sum(1 for c in [c for c in clusters if displayable(c)][:twenty] if _rule_based(c))
    if problems:
        for p in problems:
            print(f"FAIL  {p}")
        print("      CEO 2026-12-17: a rule-based card ranks after every written card\n"
              "      and prints as an attributed excerpt (at most 30 words, the\n"
              "      outlet named) or headline only. Never as Void's summary.")
        return 1
    print(f"PASS  rule-based cards: {rb} in the twenty, each after every written "
          f"card and attributed (or headline only)")
    return 0


def main(path: str | None = None) -> int:
    rc = size_gate()
    rc = archive_gate() or rc
    return feed_check(path) or rc


def feed_check(path: str | None = None) -> int:
    feed_path = pathlib.Path(path) if path else FEED
    if not feed_path.exists():
        print(f"FAIL  no feed at {feed_path}")
        return 1
    try:
        minimum = json.loads(CONFIG.read_text(encoding="utf-8"))["minDisplayable"]
    except Exception as exc:
        print(f"FAIL  could not read minDisplayable from {CONFIG}: {exc}")
        return 1

    data = json.loads(feed_path.read_text(encoding="utf-8"))
    clusters = data.get("clusters") or []
    ok = [c for c in clusters if displayable(c)]

    print(f"feed {feed_path.name}: builtAt {data.get('builtAt')}")
    print(f"  clusters emitted: {len(clusters)}")
    print(f"  displayable ({MIN_SOURCES}+ sources, real summary): {len(ok)}")
    print(f"  required by frontend/config/feed.json: {minimum}")

    try:
        twenty = int(json.loads(CONFIG.read_text(encoding="utf-8"))["displayed"])
    except Exception:
        twenty = minimum
    excerpt_rc = excerpt_gate(clusters, twenty)

    if len(ok) < minimum:
        untiered = sum(1 for c in clusters
                       if (c.get("source_count") or 0) >= MIN_SOURCES
                       and not (c.get("summary_tier") or "").strip())
        print(
            f"\nFAIL  only {len(ok)} displayable stories against {minimum} required.\n"
            f"      {untiered} cluster(s) have the sources but no summary_tier, which\n"
            f"      means the summariser did not reach them. The usual cause is the\n"
            f"      gemini-2.5-flash 20-per-day cap.\n"
            f"      COMMITTING THIS WOULD FREEZE THE SITE: serverFeed.ts throws below\n"
            f"      the threshold, so the Cloudflare build and every branch's\n"
            f"      build-check fail until the data is replaced. Leaving the previous\n"
            f"      day's data in place is the better failure."
        )
        return 1

    print("\nPASS  the emitted feed can fill the front page")
    return excerpt_rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
