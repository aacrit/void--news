"""Mix On Air from a person's recorded read. LOCAL ONLY.

    python scripts/onair_human.py                       # today's AM edition, the defaults below
    python scripts/onair_human.py --list-cues           # the cue numbering the hub's export must use
    python scripts/onair_human.py --export X --out Y --brief Z --edition-at 2026-12-05T09:07:00Z

Reads the edition's stored script from brief.json (word for word, the
dated edition), the recording hub's export.json (the kept takes), and runs
onair_producer.produce_show with the HumanEngine: the same score, seed,
ducking, loudness, chapters and promo as the Kokoro render of that
edition. Writes <stem>.mp3, <stem>.chapters.json, <stem>.script.txt and
<stem>.render.json to --out, then prints duration, integrated loudness and
true peak, measured from the MP3.

Custody: refuses to run in CI, and refuses an --out inside any git working
copy, so a render of the founder's voice cannot land where `git add` sees it.
The MP3 carries an ID3 TXXX "void-custody: human" tag; tests/test_audio_custody.py
fails any commit of such a file under frontend/public/audio.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

from briefing.onair_human import (CUSTODY_TAG, CUSTODY_VALUE, HUMAN_VOICE_LABEL,  # noqa: E402
                                  HumanEngine, in_ci)

TAKES = Path("C:/void-takes/onair/2026-12-05-am")
DEFAULT_EXPORT = TAKES / "export.json"
DEFAULT_OUT = TAKES / "out"
DEFAULT_BRIEF = ROOT / "frontend" / "public" / "data" / "brief.json"


def inside_git_worktree(p: Path) -> Path | None:
    """The working copy that contains p (or would, once created), else None."""
    p = p.resolve()
    for d in [p, *p.parents]:
        if (d / ".git").exists():
            return d
    probe = next((d for d in [p, *p.parents] if d.exists()), None)
    if probe is not None and shutil.which("git"):
        r = subprocess.run(["git", "-C", str(probe), "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip())
    return None


def guard(out: Path) -> str | None:
    if in_ci():
        return "refusing to run in CI: a recorded read is mixed on the local machine only"
    wt = inside_git_worktree(out)
    if wt is not None:
        return f"refusing --out {out}: it is inside the git working copy {wt}"
    return None


def edition_moment(brief: dict, arg: str | None) -> datetime:
    """The edition's own moment, so the stem (am/pm), the score seed and the
    promo are the Kokoro render's. --edition-at overrides."""
    if arg:
        return datetime.fromisoformat(arg.replace("Z", "+00:00")).astimezone(timezone.utc)
    url = (brief.get("audio_url") or "").split("?")[0]
    m = re.search(r"(\d{4}-\d{2}-\d{2})-(am|pm)\.mp3$", url)
    if m:
        d = datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return d.replace(hour=9 if m.group(2) == "am" else 15, minute=7)
    raw = brief.get("created_at") or ""
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)


def load_show(brief: dict):
    from briefing.onair_show import parse_show
    show = parse_show(brief["audio_script"])
    # the Kokoro render's chapters already carry each ranked story's cluster;
    # binding from them keeps the chapters (and their permalinks) identical
    by_rank = {c.get("rank"): c.get("cluster_id") for c in (brief.get("audio_chapters") or [])
               if isinstance(c, dict) and c.get("rank") is not None}
    for seg in show.segments:
        if seg.rank is not None and not seg.cluster_id and by_rank.get(seg.rank):
            seg.cluster_id = by_rank[seg.rank]
    return show


def measure(mp3: Path) -> dict:
    ff = shutil.which("ffmpeg")
    if not ff:
        return {}
    p = subprocess.run([ff, "-hide_banner", "-nostats", "-i", str(mp3), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    tail = (p.stderr or "")[-2500:]
    i = re.search(r"Integrated loudness:\s+I:\s+(-?[\d.]+) LUFS", tail)
    lra = re.search(r"LRA:\s+(-?[\d.]+) LU", tail)
    tp = re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS", tail)
    return {"lufs": float(i.group(1)) if i else None, "lra": float(lra.group(1)) if lra else None,
            "true_peak_dbfs": float(tp.group(1)) if tp and tp.group(1) != "-inf" else None}


def tag_custody(mp3: Path) -> bool:
    try:
        from mutagen.id3 import ID3, TXXX
    except ImportError:
        print("  mutagen not installed; the custody tag is missing")
        return False
    tags = ID3(str(mp3))
    tags.delall(f"TXXX:{CUSTODY_TAG}")
    tags.add(TXXX(encoding=0, desc=CUSTODY_TAG, text=[CUSTODY_VALUE]))   # latin-1: stays plain bytes in ID3v2.3
    tags.save(str(mp3), v2_version=3)
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--export", type=Path, default=DEFAULT_EXPORT)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--brief", type=Path, default=DEFAULT_BRIEF, help="the edition's brief.json (script + chapters)")
    ap.add_argument("--edition-at", default=None, help="ISO moment of the edition (default: from the brief's audio_url)")
    ap.add_argument("--voice-label", default=HUMAN_VOICE_LABEL)
    ap.add_argument("--list-cues", action="store_true", help="print the cue numbering and exit")
    a = ap.parse_args(argv)

    why = guard(a.out)
    if why:
        print(why, file=sys.stderr)
        return 2
    brief = json.loads(a.brief.read_text(encoding="utf-8"))
    show = load_show(brief)
    from briefing.onair_producer import build_cues, produce_show, permalinks_from_archive

    if a.list_cues:
        for c in build_cues(show, None):
            print(f"{c.idx:3d} {c.kind:8s} {c.role} {c.text[:90]}")
        return 0

    eng = HumanEngine(a.export, voice_label=a.voice_label)
    ok, why = eng.available()
    if not ok:
        print(f"the recorded read is not ready: {why}", file=sys.stderr)
        return 1
    when = edition_moment(brief, a.edition_at)
    print(f"Edition {when.isoformat()} ({'am' if when.hour < 12 else 'pm'}), {len(eng.lines)} recorded lines")
    opinion = brief.get("opinion_headline") if brief.get("opinion_text") else None
    res = produce_show(show, None, brief.get("edition") or "world", opinion_headline=opinion,
                       permalinks=permalinks_from_archive(), engines=[eng], out_dir=a.out,
                       date=when, label="human")
    if res is None or not res.local_path:
        print("no episode produced", file=sys.stderr)
        return 1
    mp3 = Path(res.local_path)
    tag_custody(mp3)
    data = mp3.read_bytes()
    m = measure(mp3)
    record = {**res.as_row_fields(), "audio_file_size": len(data),
              "sha256": hashlib.sha256(data).hexdigest(), "mp3": str(mp3),
              "chapters_file": str(mp3.with_suffix("").with_suffix(".chapters.json")),
              "brief_id": brief.get("id"), "edition_at": when.isoformat(),
              "measured": m, "timing": res.timing}
    rec_path = mp3.with_suffix("").with_suffix(".render.json")
    rec_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    dur = res.duration_seconds
    print(f"\nduration {int(dur // 60)}:{int(dur % 60):02d} ({dur}s), {len(data) / 1024 / 1024:.2f} MB")
    print(f"loudness {m.get('lufs')} LUFS integrated, true peak {m.get('true_peak_dbfs')} dBFS, LRA {m.get('lra')} LU")
    print(f"chapters {[ (c['title'], c['startTime']) for c in res.chapters ]}")
    print(f"label {res.voice_label!r}, voice {res.voices}")
    print(f"wrote {mp3}\n      {rec_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
