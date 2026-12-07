#!/usr/bin/env python3
"""Encrypted off-cache backup of pipeline_state.db (WS6, 2026-12).

WHY. The state DB holds the permanent `printed_stories` archive (every
/story/<id> permalink) and the pipeline's memory. Its only durability was the
Actions cache plus a 90-day artifact, so a cache eviction followed by an
expired artifact loses the archive. This script puts a second copy in a GitHub
Release asset, the pattern `pipeline/history/release_store.py` already uses.

THE REPO IS PUBLIC, so a Release asset is public. Two independent guards:

 1. SCRUB. The state holds publisher prose (`articles.full_text`,
    `articles.summary`, `article_claims.source_sentence` / `claim_text`) and
    third-party Instagram text (`ig_comments`, `ig_dms`, `ig_mentions`), plus
    `live_updates.summary` and old engine payloads (see SCRUB). Publishing
    that violates docs/IP-COMPLIANCE.md. Those columns are blanked in a COPY
    before it is compressed. The copy is the only thing that is ever
    encrypted or uploaded; the live DB is never touched. The printed archive
    carries Void's own words, not the publisher's, and is kept whole.
 2. ENCRYPT. AES-256-GCM, key from scrypt over VOID_STATE_BACKUP_KEY. With no
    key there is no code path that writes or uploads a backup: `backup` prints
    a warning and writes nothing. There is no plaintext flag, and `upload`
    refuses any file that is not a VSB1 container.

Format `VSB1`: magic(4) | salt(16) | nonce(12) | AES-GCM(gzip(sqlite)); the
header is authenticated data, so a truncated or edited file fails to decrypt.

    python3 scripts/state_backup.py backup  --db pipeline_state.db --out DIR
    python3 scripts/state_backup.py upload  FILE [--keep 8]      (GITHUB_TOKEN)
    python3 scripts/state_backup.py fetch   --out DIR            (latest asset)
    python3 scripts/state_backup.py verify  FILE                 (decrypt + check)
    python3 scripts/state_backup.py restore FILE --db pipeline_state.db [--force]

Losing VOID_STATE_BACKUP_KEY makes every backup unreadable. Keep a copy offline.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

MAGIC = b"VSB1"
KEY_ENV = "VOID_STATE_BACKUP_KEY"
TAG = "state-backup"
ASSET_RE = re.compile(r"^state-\d{8}T\d{4}Z\.db\.gz\.enc$")
DEFAULT_KEEP = 8
MIN_KEY_LEN = 16

# (table, column, replacement). Blanked in the copy only.
SCRUB = [
    ("articles", "full_text", None),
    ("articles", "summary", None),
    ("article_claims", "source_sentence", None),
    ("article_claims", "claim_text", ""),       # NOT NULL
    ("ig_comments", "text", ""),                # NOT NULL, third-party text
    ("ig_comments", "raw", None),               # the whole third-party payload
    ("ig_dms", "text", None),
    ("ig_dms", "raw", None),
    ("ig_mentions", "caption", None),           # third-party captions
    ("ig_mentions", "raw", None),
    ("ig_hashtag_candidates", "caption", None),
    ("live_updates", "summary", None),          # the publisher's own summary
    ("engine_snapshots", "payload", "{}"),      # NOT NULL; no writer left, may hold article data
    ("sandbox_runs", "result_payload", None),   # engine output, same reason
]

# Every table in migration/schema_pipeline.sql is classified, so a column
# added later cannot reach a public release unexamined
# (tests/test_state_backup.py SB-07). KEEP_TABLES hold Void's own words,
# metadata, scores and ids. A MIXED table keeps the TEXT columns listed here;
# every other TEXT column in it must be in SCRUB.
KEEP_TABLES = {
    "sources", "bias_scores", "story_clusters", "cluster_articles", "categories",
    "article_categories", "pipeline_runs", "source_topic_lean", "cluster_archive",
    "story_memory", "daily_briefs", "weekly_digests", "source_claim_accuracy",
    "history_events", "history_perspectives", "history_media", "history_connections",
    "history_arcs", "history_arc_perspectives", "history_arc_chapters",
    "history_arc_chapter_perspectives", "history_arc_events", "history_arc_statistics",
    "revolt_events", "revolt_perspectives", "revolt_media", "revolt_connections",
    "revolt_metrics", "ig_posts", "engine_runs", "printed_days", "printed_stories",
}
KEEP_COLS = {
    "articles": {"id", "source_id", "url", "title", "author", "published_at", "fetched_at",
                 "section", "image_url", "created_at", "updated_at", "wire_origin_publisher_id"},
    "article_claims": {"id", "article_id", "cluster_id", "subject_entity", "subject_entity_type",
                       "claim_type", "status", "corroborating_sources", "contradiction_type",
                       "contradicting_claim_id", "created_at", "updated_at"},
    "live_updates": {"id", "story_memory_id", "article_url", "title", "source_slug", "source_name",
                     "published_at", "update_summary", "summarized_at", "discovered_at",
                     "merged_into_cluster_id", "created_at"},
    "ig_comments": {"id", "created_at", "ig_comment_id", "ig_media_id", "parent_id", "ig_user_id",
                    "ig_username", "reply_drafted", "reply_sent_at", "reply_ig_id"},
    "ig_dms": {"id", "created_at", "ig_thread_id", "ig_message_id", "ig_user_id", "ig_username",
               "priority", "matched_keywords"},
    "ig_mentions": {"id", "created_at", "ig_media_id", "ig_user_id", "ig_username", "permalink"},
    "ig_hashtag_candidates": {"id", "created_at", "hashtag", "ig_media_id", "ig_user_id",
                              "ig_username", "permalink"},
    "engine_snapshots": {"id", "engine_run_id", "created_at"},
    "sandbox_runs": {"id", "base_snapshot_id", "param_overrides", "status", "triggered_via",
                     "error_message", "created_at", "completed_at"},
}
# Tables a restore must contain.
MUST_HAVE = ("printed_stories", "printed_days")


def _key() -> str | None:
    k = os.environ.get(KEY_ENV, "")
    return k if len(k) >= MIN_KEY_LEN else None


def _derive(key: str, salt: bytes) -> bytes:
    return hashlib.scrypt(key.encode(), salt=salt, n=2 ** 15, r=8, p=1,
                          maxmem=128 * 1024 * 1024, dklen=32)


def encrypt_bytes(data: bytes, key: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(key) < MIN_KEY_LEN:
        raise ValueError("key too short")
    salt, nonce = os.urandom(16), os.urandom(12)
    header = MAGIC + salt + nonce
    return header + AESGCM(_derive(key, salt)).encrypt(nonce, data, header)


def decrypt_bytes(blob: bytes, key: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if blob[:4] != MAGIC or len(blob) < 48:
        raise ValueError("not a VSB1 backup")
    header = blob[:32]
    salt, nonce = blob[4:20], blob[20:32]
    return AESGCM(_derive(key, salt)).decrypt(nonce, blob[32:], header)


def scrub_copy(db: Path, dest: Path) -> dict:
    """Copy `db` to `dest` through the sqlite backup API, blank the publisher
    columns, VACUUM. Returns what was blanked."""
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dst = sqlite3.connect(dest)
    src.backup(dst)
    src.close()
    done = {}
    for table, col, repl in SCRUB:
        cols = [r[1] for r in dst.execute(f'PRAGMA table_info("{table}")')]
        if col not in cols:
            continue
        cur = dst.execute(f'UPDATE "{table}" SET "{col}" = ?', (repl,))
        done[f"{table}.{col}"] = cur.rowcount
    dst.commit()
    dst.execute("VACUUM")
    dst.close()
    return done


def counts(db: Path) -> dict:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    out = {}
    for (name,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        out[name] = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
    con.close()
    return out


def schema(db: Path) -> list:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' "
                       "ORDER BY type, name").fetchall()
    con.close()
    return rows


def backup(db: Path, out_dir: Path) -> Path | None:
    key = _key()
    if not key:
        print(f"::warning::{KEY_ENV} is absent or under {MIN_KEY_LEN} characters; "
              "no backup written, nothing uploaded.")
        return None
    if not db.exists():
        raise SystemExit(f"error: {db} does not exist")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%MZ")
    with tempfile.TemporaryDirectory() as td:
        scrubbed = Path(td) / "state.db"
        done = scrub_copy(db, scrubbed)
        raw = gzip.compress(scrubbed.read_bytes(), compresslevel=6)
    blob = encrypt_bytes(raw, key)
    dest = out_dir / f"state-{stamp}.db.gz.enc"
    dest.write_bytes(blob)
    print(f"backup: {dest.name} {len(blob) // 1024} KB; blanked {done}")
    return dest


def restore_bytes(blob: bytes, key: str, dest: Path) -> dict:
    """Decrypt to `dest`, check integrity, return its row counts."""
    raw = gzip.decompress(decrypt_bytes(blob, key))
    dest.write_bytes(raw)
    con = sqlite3.connect(dest)
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.close()
    if ok != "ok":
        raise SystemExit(f"error: integrity_check says {ok}")
    c = counts(dest)
    for t in MUST_HAVE:
        if t not in c:
            raise SystemExit(f"error: restored DB has no {t} table")
    return c


def cmd_verify(path: Path) -> int:
    key = _key()
    if not key:
        print(f"error: {KEY_ENV} is required", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as td:
        c = restore_bytes(path.read_bytes(), key, Path(td) / "v.db")
    print("verify ok: " + ", ".join(f"{k}={v}" for k, v in c.items() if k in MUST_HAVE or v))
    if c["printed_stories"] == 0:
        print("warning: printed_stories is empty", file=sys.stderr)
    return 0


def cmd_restore(path: Path, db: Path, force: bool) -> int:
    key = _key()
    if not key:
        print(f"error: {KEY_ENV} is required", file=sys.stderr)
        return 2
    if db.exists() and not force:
        print(f"error: {db} exists; pass --force to replace it", file=sys.stderr)
        return 2
    tmp = db.with_suffix(db.suffix + ".restoring")
    c = restore_bytes(path.read_bytes(), key, tmp)
    os.replace(tmp, db)
    print(f"restored {db}: printed_stories={c['printed_stories']}, tables={len(c)}. "
          "Article text was scrubbed from the backup: the next run refetches it.")
    return 0


# ── GitHub Release store ─────────────────────────────────────────────────
def _rs():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pipeline.history import release_store as rs
    return rs


def cmd_upload(path: Path, keep: int) -> int:
    rs = _rs()
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("error: GITHUB_TOKEN is required", file=sys.stderr)
        return 2
    data = path.read_bytes()
    if not ASSET_RE.match(path.name) or data[:4] != MAGIC:
        print("error: refusing to upload anything that is not a VSB1 backup", file=sys.stderr)
        return 2
    rel = rs._release(token, TAG)
    rs._req(f"{rs.UPLOADS}/releases/{rel['id']}/assets?name={path.name}", method="POST",
            data=data, ctype="application/octet-stream", token=token, raw=True)
    print(f"stored {path.name}")
    rel = rs._release(token, TAG)
    names = sorted((a for a in rel["assets"] if ASSET_RE.match(a["name"])), key=lambda a: a["name"])
    for a in (names[:-keep] if keep > 0 else []):
        rs._req(f"{rs.API}/releases/assets/{a['id']}", method="DELETE", token=token)
        print(f"pruned {a['name']}")
    return 0


def cmd_fetch(out: Path) -> int:
    rs = _rs()
    rel = rs._release(os.environ.get("GITHUB_TOKEN"), TAG)
    names = sorted((a for a in rel["assets"] if ASSET_RE.match(a["name"])), key=lambda a: a["name"])
    if not names:
        print("error: no state backups on the release", file=sys.stderr)
        return 1
    a = names[-1]
    out.mkdir(parents=True, exist_ok=True)
    data = rs._req(a["browser_download_url"], raw=True)
    (out / a["name"]).write_bytes(data)
    print(f"fetched {a['name']}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Encrypted state DB backup")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--db", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    u = sub.add_parser("upload")
    u.add_argument("file", type=Path)
    u.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    f = sub.add_parser("fetch")
    f.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("verify")
    v.add_argument("file", type=Path)
    r = sub.add_parser("restore")
    r.add_argument("file", type=Path)
    r.add_argument("--db", type=Path, required=True)
    r.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "backup":
        backup(a.db, a.out)
        return 0
    if a.cmd == "upload":
        return cmd_upload(a.file, a.keep)
    if a.cmd == "fetch":
        return cmd_fetch(a.out)
    if a.cmd == "verify":
        return cmd_verify(a.file)
    return cmd_restore(a.file, a.db, a.force)


if __name__ == "__main__":
    sys.exit(main())
