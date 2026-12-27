#!/usr/bin/env python3
"""Widen archive rows printed under the old 60-member cap (CEO 2026-12-25).

Standalone: reads the archive shards (``frontend/build-data/archive/``), the git history of
``frontend/public/data/deepdive/<cluster>.json`` (the run's own served Deep
Dive), and optionally a state snapshot opened READ-ONLY. Writes nothing
unless ``--write``. Never imports ``export_static`` (importing it runs the
export).

A row is widened only when pipeline/archive/widen.py proves the Deep Dive file
holds the same membership the run printed; every other row keeps its 60 and
its page keeps saying "60 of N shown". Corrections are applied after the
widening (corrections.apply_members), so a member a correction removed cannot
come back, and the result is checked for that before it is written.

    python3 scripts/widen_archive_members.py                       # report
    python3 scripts/widen_archive_members.py --git-dir /path/full.git \\
        --state /path/pipeline_state.db --write

``--git-dir`` matters because the session's clone is usually shallow: a
blobless full clone (``git clone --filter=blob:none --bare``) reaches every
edition's Deep Dive file and fetches only the blobs it reads.

The export keeps the result: export_static.py carries a committed row's wider
list over the database's 60 (widen.carry_wider), since the state database
still holds the 60 and rebuilds the archive from them every run.
"""
from __future__ import annotations

import argparse
import collections
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "pipeline"))

from archive.print_archive import MEMBER_CAP  # noqa: E402
from archive.widen import OLD_MEMBER_CAP, widen_row  # noqa: E402
from editorial import corrections  # noqa: E402
from utils.bias_aggregation import state_affiliated_names  # noqa: E402
from utils.archive_store import load_archive, write_archive  # noqa: E402

DD = "frontend/public/data/deepdive"


def git(git_dir: str, *args: str) -> str:
    return subprocess.run(["git", "--git-dir", git_dir, *args],
                          capture_output=True, text=True, check=False).stdout


def versions(git_dir: str, cid: str) -> list[list]:
    """Every committed version of the cluster's Deep Dive file, newest first."""
    path = f"{DD}/{cid}.json"
    out = []
    for sha in git(git_dir, "log", "--format=%H", "main", "--", path).split():
        raw = git(git_dir, "show", f"{sha}:{path}")
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, list):
            out.append(data)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--build-dir", default=str(REPO / "frontend/build-data"),
                    help="the directory holding archive/ (or a legacy archive.json)")
    ap.add_argument("--git-dir", default=str(REPO / ".git"))
    ap.add_argument("--state", help="state snapshot, opened read-only (article ids, outlet ids)")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    build_dir = Path(args.build_dir)
    rows = load_archive(build_dir)

    # Outlet ids: the state's own article rows first, then the roster table,
    # then the archive's own members. An outlet name with two ids and no
    # other evidence is left unresolved and the row is not widened.
    art_src: dict[str, str] = {}
    art_wire: dict[str, bool] = {}
    by_name_url: dict[tuple, set] = collections.defaultdict(set)
    if args.state:
        con = sqlite3.connect(f"file:{args.state}?mode=ro", uri=True)
        for aid, sid, wire in con.execute("SELECT id, source_id, is_wire_copy FROM articles"):
            art_src[str(aid)] = sid
            art_wire[str(aid)] = bool(wire)
        for sid, name, url in con.execute("SELECT id, name, url FROM sources"):
            by_name_url[(name, url)].add(sid)
        con.close()
    by_name: dict[str, set] = collections.defaultdict(set)
    for r in rows:
        for m in r.get("members") or []:
            if m.get("source_name") and m.get("source_id"):
                by_name[m["source_name"]].add(m["source_id"])

    def resolver(row):
        own: dict[str, set] = collections.defaultdict(set)
        for m in row.get("members") or []:
            own[m.get("source_name")].add(m.get("source_id"))

        def resolve(article: dict, known: dict):
            if known:
                return known.get("source_id")
            if str(article.get("id")) in art_src:
                return art_src[str(article["id"])]
            src = article.get("source") or {}
            for pool in (own.get(src.get("name")),
                         by_name_url.get((src.get("name"), src.get("url"))),
                         by_name.get(src.get("name"))):
                if pool and len(pool) == 1:
                    return next(iter(pool))
                if pool:
                    return None
            return None
        return resolve

    capped = [r for r in rows if len(r.get("members") or []) == OLD_MEMBER_CAP
              and (r.get("member_count") or 0) > OLD_MEMBER_CAP]
    reasons: collections.Counter = collections.Counter()
    widened = 0
    added = 0
    kept: list[tuple] = []
    for r in capped:
        vs = versions(args.git_dir, r["source_cluster_id"])
        if not vs:
            reasons["no Deep Dive file in git history"] += 1
            kept.append((r["printed_on"], r["id"][:8], "no Deep Dive file in git history"))
            continue
        why = None
        for dd in vs:
            new, why = widen_row(r, dd, resolver(r), art_wire, MEMBER_CAP)
            if new is not None:
                added += len(new) - len(r["members"])
                r["members"] = new
                widened += 1
                break
        if why != "ok":
            reasons[why.split(" ")[0] + " " + " ".join(why.split(" ")[1:2])] += 1
            kept.append((r["printed_on"], r["id"][:8], why))

    # Corrections after widening: a removed member never comes back.
    state = state_affiliated_names(json.loads((REPO / "data/sources.json").read_text(encoding="utf-8")))
    for line in corrections.apply_members(rows, key="source_cluster_id", state_names=state):
        print(f"  [correction] {line}")
    left = corrections.unapplied_members(rows, key="source_cluster_id")
    if left:
        print("FAIL  corrections not applied after widening:", *left, sep="\n  ")
        return 1

    still = sum(1 for r in rows if len(r.get("members") or []) < (r.get("member_count") or 0))
    print(f"capped at {OLD_MEMBER_CAP}: {len(capped)} rows; widened {widened} "
          f"(+{added} members); not proven: {len(capped) - widened}")
    for k, n in reasons.most_common():
        print(f"  {n:4}  {k}")
    for day, rid, why in sorted(kept, reverse=True):
        print(f"    {day} {rid}  {why}")
    print(f"rows still listing fewer members than member_count: {still}")
    if args.write:
        # export_static's own writer and format, so the diff is only the widening.
        shards = write_archive(build_dir, rows)
        print(f"wrote {build_dir}/archive/ ({len(rows)} rows in {len(shards)} shard(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
