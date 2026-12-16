#!/usr/bin/env python3
"""Cut every article body in a state database to a 300-character excerpt.

The state database (`pipeline_state.db`) is uploaded as the
`void-state-snapshot` artifact of a PUBLIC repository on every run, failed
runs included. Until 2026-12-16 step 10 of `pipeline/main.py` truncated
`articles.full_text` row by row for the articles THAT run stored, and skipped
opinion articles for an Op-Ed page no route serves. So the snapshot carried
publisher prose: 82,247 rows and 19,736,652 characters on 2026-12-16, the
longest body 38,295 characters (security audit 2026-12-16, finding 1), against
the top control in `docs/IP-COMPLIANCE.md`.

This is one SQL sweep over EVERY row, so the residue of a run that died before
step 10 is cleaned by the next one. It is idempotent: a cut row is exactly
300 characters and the sweep only touches rows over 300.

`PRAGMA secure_delete` is switched on first, so the bytes a cut frees are
zeroed rather than left in the file's free pages. Pages freed before this ran
can still hold old text; the CLI therefore VACUUMs by default, which rebuilds
the file without them (`--no-vacuum` skips it).

Used by step 10 of `pipeline/main.py` (on the pipeline's own connection) and,
as a CLI, before the state snapshot is taken:

    python scripts/scrub_state.py pipeline_state.db
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

MAX_CHARS = 300
_KEEP = MAX_CHARS - 3  # 297 characters and "...", as step 10 always wrote

_SCRUB_SQL = (
    "UPDATE articles SET full_text = substr(full_text, 1, ?) || '...' "
    "WHERE full_text IS NOT NULL AND length(full_text) > ?"
)


def _has_articles(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles'"
    ).fetchone()
    return row is not None


def count_over(conn: sqlite3.Connection, limit: int = MAX_CHARS) -> int:
    """Rows whose full_text is longer than `limit` characters."""
    if not _has_articles(conn):
        return 0
    return conn.execute(
        "SELECT count(*) FROM articles WHERE length(full_text) > ?", (limit,)
    ).fetchone()[0]


def scrub_connection(conn: sqlite3.Connection) -> int:
    """Cut every over-length body on an open connection. Returns rows cut."""
    if not _has_articles(conn):
        return 0
    conn.execute("PRAGMA secure_delete = ON")
    cur = conn.execute(_SCRUB_SQL, (_KEEP, MAX_CHARS))
    n = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
    conn.commit()
    return n


def scrub(path: str, vacuum: bool = False) -> int:
    """Open `path`, cut every over-length body, optionally VACUUM. Rows cut."""
    conn = sqlite3.connect(path)
    try:
        n = scrub_connection(conn)
        if vacuum:
            conn.execute("VACUUM")
        return n
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("db", help="path to a SQLite state database")
    ap.add_argument("--no-vacuum", action="store_true",
                    help="skip the VACUUM that drops previously freed pages")
    args = ap.parse_args(argv)
    if not os.path.isfile(args.db):
        print(f"scrub_state: no such database: {args.db}", file=sys.stderr)
        return 2
    n = scrub(args.db, vacuum=not args.no_vacuum)
    conn = sqlite3.connect(args.db)
    try:
        left = count_over(conn)
    finally:
        conn.close()
    print(f"scrub_state: {n} rows scrubbed to {MAX_CHARS} characters; "
          f"{left} rows over {MAX_CHARS} remain"
          + ("" if args.no_vacuum else "; vacuumed"))
    return 0 if left == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
