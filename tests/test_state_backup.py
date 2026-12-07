#!/usr/bin/env python3
"""The state backup: round trip, and no plaintext path (WS6, 2026-12).

SB-01  backup -> decrypt -> restore reproduces the schema and every row count
       of the tables that are not scrubbed (printed_stories above all).
SB-02  publisher prose never reaches the artifact: the scrubbed columns are
       blank in the restored DB and the planted sentence is in no byte of the
       ciphertext or of the decrypted payload.
SB-03  no key, no backup: with the key unset or short, `backup` writes nothing
       and `upload` refuses a file that is not a VSB1 container.
SB-04  the wrong key, a flipped byte and a truncation all fail to decrypt.
SB-05  restore will not overwrite an existing DB without --force.
SB-06  the live DB is not modified by a backup.

    python3 tests/test_state_backup.py
"""
from __future__ import annotations

import gzip
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import state_backup as sb  # noqa: E402

KEY = "correct horse battery staple, 2026"
PROSE = "Rescue workers recovered sixteen bodies from the collapsed ferry terminal on Tuesday."
fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails += 1


def make_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(f"""
    CREATE TABLE articles (id TEXT PRIMARY KEY, title TEXT, summary TEXT, full_text TEXT);
    CREATE TABLE article_claims (id TEXT PRIMARY KEY, claim_text TEXT NOT NULL, source_sentence TEXT);
    CREATE TABLE live_updates (id TEXT PRIMARY KEY, title TEXT, summary TEXT);
    CREATE TABLE ig_mentions (id TEXT PRIMARY KEY, caption TEXT, raw TEXT);
    CREATE TABLE engine_snapshots (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
    CREATE TABLE printed_days (printed_on TEXT PRIMARY KEY, story_count INTEGER);
    CREATE TABLE printed_stories (id TEXT PRIMARY KEY, printed_on TEXT, title TEXT, summary TEXT);
    CREATE INDEX idx_ps_day ON printed_stories(printed_on);
    """)
    for i in range(50):
        con.execute("INSERT INTO articles VALUES (?,?,?,?)", (f"a{i}", f"t{i}", PROSE, PROSE * 20))
        con.execute("INSERT INTO article_claims VALUES (?,?,?)", (f"c{i}", PROSE, PROSE))
        con.execute("INSERT INTO live_updates VALUES (?,?,?)", (f"l{i}", f"t{i}", PROSE))
        con.execute("INSERT INTO ig_mentions VALUES (?,?,?)", (f"m{i}", PROSE, PROSE))
        con.execute("INSERT INTO engine_snapshots VALUES (?,?)", (f"e{i}", PROSE))
    for d in range(3):
        con.execute("INSERT INTO printed_days VALUES (?,?)", (f"2026-12-0{d + 1}", 20))
        for p in range(20):
            con.execute("INSERT INTO printed_stories VALUES (?,?,?,?)",
                        (f"s{d}-{p}", f"2026-12-0{d + 1}", f"Headline {d}-{p}", "Void's own summary."))
    con.commit()
    con.close()


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    live = td / "pipeline_state.db"
    make_db(live)
    before = digest(live)
    os.environ[sb.KEY_ENV] = KEY

    enc = sb.backup(live, td / "out")
    check("SB-01 backup wrote a VSB1 file", bool(enc) and enc.read_bytes()[:4] == b"VSB1")
    check("SB-06 the live DB is byte-identical after a backup", digest(live) == before)

    restored = td / "restored.db"
    c = sb.restore_bytes(enc.read_bytes(), KEY, restored)
    orig = sb.counts(live)
    check("SB-01 row counts equal for every table", c == orig, f"{c} != {orig}")
    check("SB-01 schema equal", sb.schema(live) == sb.schema(restored))
    check("SB-01 printed_stories rows equal", c["printed_stories"] == 60)
    con = sqlite3.connect(restored)
    same = con.execute("SELECT COUNT(*) FROM printed_stories WHERE summary='Void''s own summary.'").fetchone()[0]
    blank = con.execute("SELECT COUNT(*) FROM articles WHERE full_text IS NOT NULL OR summary IS NOT NULL").fetchone()[0]
    blank2 = con.execute("SELECT COUNT(*) FROM article_claims WHERE claim_text!='' OR source_sentence IS NOT NULL").fetchone()[0]
    con.close()
    check("SB-01 the archive's own text is kept whole", same == 60)
    check("SB-02 publisher columns are blank after restore", blank == 0 and blank2 == 0)
    payload = gzip.decompress(sb.decrypt_bytes(enc.read_bytes(), KEY))
    check("SB-02 no publisher sentence in the decrypted payload", PROSE.encode() not in payload)
    check("SB-02 no plaintext in the ciphertext", b"Headline" not in enc.read_bytes()
          and b"SQLite format" not in enc.read_bytes())

    # SB-03 no key, no backup
    for bad in (None, "short"):
        if bad is None:
            os.environ.pop(sb.KEY_ENV, None)
        else:
            os.environ[sb.KEY_ENV] = bad
        out = td / f"nokey-{bad}"
        r = sb.backup(live, out)
        check(f"SB-03 key={bad!r}: nothing returned", r is None)
        check(f"SB-03 key={bad!r}: nothing on disk", not out.exists() or not any(out.iterdir()))
    os.environ[sb.KEY_ENV] = KEY
    plain = td / "state-20261201T0000Z.db.gz.enc"
    plain.write_bytes(gzip.compress(live.read_bytes()))
    env = dict(os.environ, GITHUB_TOKEN="x")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "state_backup.py"), "upload", str(plain)],
                       env=env, capture_output=True, text=True)
    check("SB-03 upload refuses a plaintext gzip named like a backup",
          r.returncode == 2 and "refusing" in r.stderr, r.stderr)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "state_backup.py"), "upload", str(live)],
                       env=env, capture_output=True, text=True)
    check("SB-03 upload refuses the raw DB", r.returncode == 2 and "refusing" in r.stderr, r.stderr)
    src = (ROOT / "scripts" / "state_backup.py").read_text()
    check("SB-03 no plaintext escape hatch in the script", "--plain" not in src and "--no-encrypt" not in src)

    # SB-04
    blob = enc.read_bytes()

    def fails_to_decrypt(b: bytes, k: str) -> bool:
        try:
            sb.decrypt_bytes(b, k)
            return False
        except Exception:
            return True

    flipped = bytearray(blob)
    flipped[len(flipped) // 2] ^= 1
    hdr = bytearray(blob)
    hdr[10] ^= 1
    check("SB-04 wrong key fails", fails_to_decrypt(blob, KEY + "x"))
    check("SB-04 a flipped payload byte fails", fails_to_decrypt(bytes(flipped), KEY))
    check("SB-04 an edited header fails", fails_to_decrypt(bytes(hdr), KEY))
    check("SB-04 truncation fails", fails_to_decrypt(blob[:-20], KEY))

    # SB-05
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "state_backup.py"), "restore", str(enc),
                        "--db", str(live)], env=dict(os.environ), capture_output=True, text=True)
    check("SB-05 restore refuses to overwrite without --force", r.returncode == 2 and digest(live) == before)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "state_backup.py"), "restore", str(enc),
                        "--db", str(live), "--force"], env=dict(os.environ), capture_output=True, text=True)
    check("SB-05 --force restores", r.returncode == 0 and sb.counts(live) == orig, r.stderr)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "state_backup.py"), "verify", str(enc)],
                       env=dict(os.environ), capture_output=True, text=True)
    check("SB-01 verify command passes", r.returncode == 0 and "verify ok" in r.stdout, r.stderr)


# SB-02 for the newer scrub entries: the planted text in live_updates,
# ig_mentions and engine_snapshots is gone after a backup.
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    live = td / "pipeline_state.db"
    make_db(live)
    os.environ[sb.KEY_ENV] = KEY
    enc = sb.backup(live, td / "out")
    restored = td / "r.db"
    sb.restore_bytes(enc.read_bytes(), KEY, restored)
    con = sqlite3.connect(restored)
    left = (con.execute("SELECT COUNT(*) FROM live_updates WHERE summary IS NOT NULL").fetchone()[0]
            + con.execute("SELECT COUNT(*) FROM ig_mentions WHERE caption IS NOT NULL OR raw IS NOT NULL").fetchone()[0]
            + con.execute("SELECT COUNT(*) FROM engine_snapshots WHERE payload != '{}'").fetchone()[0])
    con.close()
    check("SB-02 live_updates, ig_mentions and engine_snapshots text is blank", left == 0, str(left))

# SB-07: every table and column in the state schema is classified. A table or
# column added later fails here until someone decides whether it is publisher
# or third-party text (SCRUB) or Void's own (KEEP), so nothing new can reach a
# public release unexamined.
import re  # noqa: E402
schema = (ROOT / "migration" / "schema_pipeline.sql").read_text()
scrub = {(t, c) for t, c, _ in sb.SCRUB}
unclassified = []
for m in re.finditer(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)\s*\((.*?)\n\);", schema, re.S):
    table, body = m.group(1), m.group(2)
    if table in sb.KEEP_TABLES:
        continue
    if table not in sb.KEEP_COLS:
        unclassified.append(table)
        continue
    for line in body.split("\n"):
        w = line.strip().split()
        # Only TEXT and JSON columns can carry prose; numbers and flags cannot.
        if len(w) < 2 or w[0].upper() in {"PRIMARY", "UNIQUE", "CHECK", "FOREIGN", "CONSTRAINT"} \
                or w[0].startswith("--") or w[1].strip(",").upper() not in {"TEXT", "JSON", "JSONB"}:
            continue
        col = w[0].strip('",')
        if (table, col) not in scrub and col not in sb.KEEP_COLS[table]:
            unclassified.append(f"{table}.{col}")
check("SB-07 every state table and column is classified scrub or keep", not unclassified, ", ".join(unclassified))
check("SB-07 no table is both kept whole and mixed", not (sb.KEEP_TABLES & set(sb.KEEP_COLS)))

print(f"\n{'FAILED' if fails else 'all state backup checks passed'} ({fails} failing)")
sys.exit(1 if fails else 0)
