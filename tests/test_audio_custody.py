"""Custody: a person's recorded voice never enters the public repo's served audio.

    python tests/test_audio_custody.py

The founder's On Air read (2026-12-05) is served from R2 so it can be taken
down; this repo is public and git history is permanent. Every human render
carries an ID3 TXXX "void-custody: human" tag (scripts/onair_human.py).

  CU-01  no tracked file under frontend/public/audio sits on a path naming a
         person's read (a human/, founder/, takes/ or recorded/ segment, or such
         a word in the file name)
  CU-02  no tracked audio file under frontend/public/audio carries the custody
         tag (checked in the first 256 KB, where ID3v2 lives); over 1 MB or not
  CU-03  no WAV is tracked under frontend/public/audio (the hub's takes are WAV)
  CU-04  the checks fail on planted cases and pass a clean Kokoro-like file
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIO_PREFIX = "frontend/public/audio/"
MARKERS = (b"void-custody", "void-custody".encode("utf-16-le"), "void-custody".encode("utf-16-be"))
HEAD_BYTES = 256 * 1024
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".aif", ".aiff")
PERSON_WORDS = re.compile(r"(?:^|[/._-])(human|founder|takes?|recorded)(?=$|[/._-])", re.I)

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        failures.append(msg)


def problems(rel_paths: list[str], root: Path) -> list[str]:
    out = []
    for rel in rel_paths:
        if not rel.startswith(AUDIO_PREFIX):
            continue
        sub = rel[len(AUDIO_PREFIX):]
        if PERSON_WORDS.search(sub):
            out.append(f"CU-01 {rel}: the path names a person's read")
        low = rel.lower()
        if low.endswith(".wav"):
            out.append(f"CU-03 {rel}: a WAV under the served audio")
        if low.endswith(AUDIO_EXT):
            p = root / rel
            try:
                with open(p, "rb") as f:
                    head = f.read(HEAD_BYTES)
            except OSError:
                continue
            if any(m in head for m in MARKERS):
                size = p.stat().st_size
                out.append(f"CU-02 {rel}: carries the void-custody tag ({size / 1024 / 1024:.1f} MB)")
    return out


def tracked() -> list[str]:
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", AUDIO_PREFIX],
                       capture_output=True, check=True)
    return [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]


def planted() -> None:
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        d = root / AUDIO_PREFIX / "world"
        d.mkdir(parents=True)
        clean = d / "2026-12-05-am.mp3"
        clean.write_bytes(b"ID3\x03\x00" + b"TIT2 On Air" + b"\x00" * 1_200_000)
        tagged = d / "2026-12-06-am.mp3"
        tagged.write_bytes(b"ID3\x03\x00" + b"TXXX\x00\x00\x00\x12\x00\x00\x03void-custody\x00human" + b"\x00" * 1_200_000)
        (root / AUDIO_PREFIX / "human").mkdir()
        (root / AUDIO_PREFIX / "human" / "x.mp3").write_bytes(b"\x00" * 10)
        (d / "line-01.wav").write_bytes(b"RIFF")
        (d / "founder-read.mp3").write_bytes(b"\x00" * 10)
        rels = [p.relative_to(root).as_posix() for p in (root / AUDIO_PREFIX).rglob("*") if p.is_file()]
        got = problems(rels, root)
        check(not problems([clean.relative_to(root).as_posix()], root), "CU-04 a clean 1.2 MB Kokoro-like MP3 passes")
        check(any(g.startswith("CU-02") and "2026-12-06-am" in g for g in got), "CU-04 a tagged MP3 fails CU-02")
        check(any(g.startswith("CU-01") and "/human/" in g for g in got), "CU-04 a human/ path fails CU-01")
        check(any(g.startswith("CU-01") and "founder-read" in g for g in got), "CU-04 a founder file name fails CU-01")
        check(any(g.startswith("CU-03") for g in got), "CU-04 a WAV fails CU-03")
        check(not problems(["frontend/public/audio/world/latest.mp3"], root) and
              not PERSON_WORDS.search("history/the-undertaking.mp3"),
              "CU-04 ordinary names (latest, history slugs) pass")
    try:
        from mutagen.id3 import ID3, TXXX
    except ImportError:
        check(True, "CU-04 mutagen not installed; the real-tag check is skipped")
        return
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / AUDIO_PREFIX / "world" / "x.mp3"
        p.parent.mkdir(parents=True)
        p.write_bytes(b"\xff\xfb\x90\x00" * 1000)
        for enc in (0, 3):    # the wrapper writes latin-1; a UTF-8 tag saved as v2.3 becomes UTF-16
            tags = ID3()
            tags.add(TXXX(encoding=enc, desc="void-custody", text=["human"]))
            tags.save(str(p), v2_version=3)
            check(any(g.startswith("CU-02") for g in problems([f"{AUDIO_PREFIX}world/x.mp3"], Path(t))),
                  f"CU-04 a real ID3v2.3 custody tag (encoding {enc}) is found by CU-02")


def main() -> int:
    print("Audio custody")
    planted()
    files = tracked()
    got = problems(files, ROOT)
    check(bool(files), f"CU-00 {len(files)} tracked files under {AUDIO_PREFIX}")
    check(not got, "CU-01..03 the served audio holds no person's read" + ("" if not got else ": " + "; ".join(got)))
    if failures:
        print(f"\nFAILED {len(failures)}")
        return 1
    print("\nall passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
