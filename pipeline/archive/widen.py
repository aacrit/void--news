"""Widening an archived story's member list past the old 60 cap (CEO 2026-12-25).

``print_archive.MEMBER_CAP`` went from 60 to 120. A row printed before that
keeps the 60 members its run wrote, and its Deep Dive says "60 of 68 shown",
until its members can be rebuilt from evidence of what they were. The state
database cannot do it: cluster ids are minted per run and articles are pruned
after a week, so not one capped row's cluster survives in it. What does
survive is the served Deep Dive of that run, ``frontend/public/data/deepdive/
<cluster>.json``, committed beside the archive and kept in git history. It
lists the cluster's articles with their outlet and bias scores, and the run's
own print step (8f) built the member list from the same cluster.

So a row is widened only when that file PROVES it is the same membership:

  * its article URLs number exactly the row's stored ``member_count`` and
    contain every one of the row's 60 archived URLs;
  * each of the 60, rebuilt from the file, equals the archived member field
    for field (outlet, tier, lean, rigor, confidence, published_at, url);
  * ``_cap_members(rebuilt, 60)`` reproduces the archived 60, the order
    included, so the rebuild is the run's own list and not a lookalike;
  * the rebuilt list's outlet count, by id and by the names the page lists,
    equals the row's stored ``source_count`` when the new cap holds it whole,
    and does not exceed it when the cap still cuts it.

A row that fails any test keeps its 60 and says "60 of N shown", which is
true. Silence beats a plausible reconstruction (Rule 1).

Members carry no publisher text (outlet, scores, URL, time), so nothing here
can grow a served summary. ``is_wire_copy`` is not in the Deep Dive file: it
is taken from the state database where the article still exists there, and
is ``None`` (unknown) otherwise; nothing reads it from the archive.

``carry_wider`` is the export's half. ``export_static.py`` rebuilds
the archive shards (``build-data/archive/``) from ``printed_stories`` every run, and the state database
still holds the 60, so a widening written only to the committed file would be
undone by the next export. ``carry_wider`` keeps the committed row's members
when they are a proven superset of the database's and within its count, and
the export applies corrections after it, so a removed member never returns.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

try:
    from archive.print_archive import MEMBER_CAP, _cap_members
except ImportError:  # imported as pipeline.archive.widen
    from pipeline.archive.print_archive import MEMBER_CAP, _cap_members

OLD_MEMBER_CAP = 60

# The fields a rebuilt member must reproduce exactly on the archived ones.
_COMPARED = ("source_id", "source_name", "tier", "lean", "rigor", "confidence",
             "url", "published_at")


def outlet_count(members: Iterable[dict[str, Any]]) -> int:
    """corrections.outlet_count, restated so this module stays importable on
    its own: distinct outlets among the members."""
    return len({m.get("source_id") or m.get("source_name") for m in members
                if m.get("source_id") or m.get("source_name")})


def page_outlets(members: Iterable[dict[str, Any]]) -> int:
    """The outlets the /story page lists: distinct names, trimmed, any case."""
    return len({(m.get("source_name") or "").strip().lower() for m in members} - {""})


def member_from_deepdive(entry: dict[str, Any], source_id: Any,
                         is_wire_copy: bool | None) -> dict[str, Any]:
    """One served Deep Dive row as a print-archive member (print_archive
    ._build_members_by_cluster's shape). The Deep Dive marks a row whose six
    axes are the default tuple as unscored; the member keeps that mark, the
    protective reading (bias_defaults: an unmarked default reads as a
    measured 50)."""
    a = entry.get("article") or {}
    src = a.get("source") or {}
    bs = (a.get("bias_scores") or [None])[0] or {}
    return {
        "source_id": source_id,
        "source_name": src.get("name", ""),
        "tier": src.get("tier", "independent"),
        "lean": bs.get("political_lean"),
        "rigor": bs.get("factual_rigor"),
        "confidence": bs.get("confidence"),
        **({"lean_unscored": True} if bs.get("lean_unscored") else {}),
        "url": a.get("url"),
        "published_at": a.get("published_at"),
        "is_wire_copy": is_wire_copy,
    }


def widen_row(row: dict[str, Any], deepdive: list[dict[str, Any]],
              resolve_source: Callable[[dict[str, Any], dict[str, Any]], Any],
              wire_by_article: dict[str, bool],
              cap: int = MEMBER_CAP) -> tuple[list[dict[str, Any]] | None, str]:
    """Return (widened members, "ok") or (None, the reason it is not proven)."""
    old = list(row.get("members") or [])
    stored = row.get("member_count") or 0
    if len(old) != OLD_MEMBER_CAP or stored <= OLD_MEMBER_CAP:
        return None, "not capped at the old cap"
    urls = [((e.get("article") or {}).get("url")) for e in deepdive]
    if len(urls) != stored or len(set(urls)) != len(urls):
        return None, f"deepdive lists {len(urls)} articles, the row {stored}"
    by_url = {m.get("url"): m for m in old}
    if not set(by_url) <= set(urls):
        return None, "deepdive does not hold every archived member"

    # The run's own order: print_archive iterates article ids sorted.
    rebuilt: list[dict[str, Any]] = []
    for e in sorted(deepdive, key=lambda e: str((e.get("article") or {}).get("id"))):
        a = e.get("article") or {}
        known = by_url.get(a.get("url"))
        sid = resolve_source(a, known or {})
        if sid is None:
            return None, f"outlet {((a.get('source') or {}).get('name'))!r} has no single id"
        wire = known.get("is_wire_copy") if known else wire_by_article.get(str(a.get("id")))
        m = member_from_deepdive(e, sid, wire)
        if known is not None:
            for k in _COMPARED:
                if m.get(k) != known.get(k):
                    return None, f"rebuilt {k} {m.get(k)!r} != archived {known.get(k)!r}"
            if known.get("lean_unscored") and not m.get("lean_unscored"):
                return None, "archived member unscored, deepdive scored"
            # The archived mark is the run's own; keep exactly what it wrote.
            m = dict(known)
        rebuilt.append(m)

    if [x.get("url") for x in _cap_members(rebuilt, OLD_MEMBER_CAP)] != [x.get("url") for x in old]:
        return None, "the old cap over the rebuild is not the archived 60"
    widened = _cap_members(rebuilt, cap)
    # The count the page prints is the stored source_count; the list beside it
    # counts outlet names (lib/archive.ts archiveMembersToStorySources). Whole,
    # the list must agree with it on both readings; capped, it must not list
    # more outlets than the story has, or "N of M shown" turns into a list
    # longer than its own heading.
    sc = row.get("source_count") or 0
    ids, names = outlet_count(widened), page_outlets(widened)
    if len(widened) == len(rebuilt) and not (ids == sc == names):
        return None, f"rebuilt list has {ids} outlets ({names} names), the row {sc}"
    if ids > sc or names > sc:
        return None, f"capped list has {ids} outlets ({names} names), the row {sc}"
    return widened, "ok"


def carry_wider(db_rows: list[dict[str, Any]], committed: list[dict[str, Any]],
                removed: Callable[[str], set] = lambda cid: set()) -> int:
    """Keep a committed row's wider member list over the database's capped one.

    Taken only for the same row id and cluster, when the committed list is
    longer than the database's, no longer than the database's stored
    ``member_count``, and lists every database member except one a correction
    removed (``removed(cluster_id)``, corrections.removed_members). Returns
    the number of rows carried. Runs BEFORE corrections.apply_members, so a
    member a correction removes is removed again, never brought back."""
    by_id = {r.get("id"): r for r in committed if r.get("id")}
    carried = 0
    for d in db_rows:
        c = by_id.get(d.get("id"))
        dm = d.get("members")
        if not c or not isinstance(dm, list) or not isinstance(c.get("members"), list):
            continue
        if c.get("source_cluster_id") != d.get("source_cluster_id"):
            continue
        cm = c["members"]
        stored = d.get("member_count") or 0
        # Only a row cut at the OLD cap: a row printed under MEMBER_CAP holds
        # every member the new cap allows, and its database list is the truth.
        if len(dm) != OLD_MEMBER_CAP or not (len(dm) < len(cm) <= min(stored, MEMBER_CAP)):
            continue
        c_urls = {m.get("url") for m in cm}
        gone = removed(str(d.get("source_cluster_id") or "")) or set()
        if len(c_urls) != len(cm) or c_urls & gone:
            continue
        if any(m.get("url") not in c_urls and m.get("url") not in gone for m in dm):
            continue
        d["members"] = [dict(m) for m in cm]
        carried += 1
    return carried
