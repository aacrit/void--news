"""Publish (or roll back) a recorded On Air read: the MP3 in R2, the repo pointing at it.

    python scripts/onair_publish_human.py --render C:/void-takes/onair/2026-12-05-am/out/2026-12-05-am.render.json
        prints the upload commands and the planned edits; changes nothing
    ... --execute        uploads with wrangler, checks the public URL, then edits brief.json,
                         podcast-world.xml and the feed's episode override (commit them by PR)
    ... --edit-only      the edits without the upload (the objects are already in R2)
    python scripts/onair_publish_human.py --rollback [--execute]
        points brief.json, the feed item and the override back at the Kokoro MP3 that
        stayed in git (brief.json's audio_fallback); R2 is left alone (delete separately)

The founder's audio is never committed: it lives in R2 under the custody of
the account, and a takedown is `wrangler r2 object delete ... --remote` plus the
rollback. Refuses to run in CI.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

from briefing.onair_human import in_ci  # noqa: E402
from briefing.podcast_feed_generator import EPISODE_OVERRIDES, _itunes_duration  # noqa: E402

BUCKET = os.environ.get("VOID_HUMAN_AUDIO_BUCKET", "voidnews-human-audio")
PUBLIC_BASE = os.environ.get("VOID_HUMAN_AUDIO_BASE", "https://audio.voidvision.org").rstrip("/")
PREFIX = "onair"
CACHE_CONTROL = "public, max-age=3600"   # an hour: a takedown is felt within the hour (purge for sooner)
BRIEF = ROOT / "frontend" / "public" / "data" / "brief.json"
FEED = ROOT / "frontend" / "public" / "podcast-world.xml"
FALLBACK_FIELDS = ("audio_url", "audio_duration_seconds", "audio_file_size", "audio_chapters",
                   "news_start_seconds", "opinion_start_seconds", "audio_voice", "audio_voice_label")
OVERRIDE_FIELDS = ("audio_url", "audio_duration_seconds", "audio_file_size", "audio_chapters",
                   "audio_voice", "audio_voice_label")
UA = "void-news-publish/1.0"   # no identity in headers


def wrangler_cmd() -> list[str]:
    """WRANGLER overrides (e.g. a local node_modules/.bin/wrangler); the first
    word is resolved on PATH so npx.cmd works on Windows without a shell."""
    cmd = shlex.split(os.environ.get("WRANGLER", "npx --yes wrangler@4"), posix=False)
    cmd[0] = shutil.which(cmd[0]) or cmd[0]
    return cmd


def plan(render: dict, edition: str) -> dict:
    mp3 = Path(render["mp3"])
    side = Path(render["chapters_file"])
    stem = mp3.name[:-4]
    key = f"{PREFIX}/{edition}/{stem}"
    return {
        "stem": stem, "mp3": mp3, "chapters": side,
        "mp3_key": f"{key}.mp3", "chapters_key": f"{key}.chapters.json",
        "url": f"{PUBLIC_BASE}/{key}.mp3", "chapters_url": f"{PUBLIC_BASE}/{key}.chapters.json",
        "uploads": [
            [*wrangler_cmd(), "r2", "object", "put", f"{BUCKET}/{key}.mp3", "--file", str(mp3),
             "--content-type", "audio/mpeg", "--cache-control", CACHE_CONTROL, "--remote"],
            [*wrangler_cmd(), "r2", "object", "put", f"{BUCKET}/{key}.chapters.json", "--file", str(side),
             "--content-type", "application/json", "--cache-control", CACHE_CONTROL, "--remote"],
        ],
    }


def head(url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA, "Origin": "https://news.voidvision.org"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, {k.lower(): v for k, v in r.headers.items()}


def edit_brief(brief: dict, render: dict, p: dict) -> dict:
    out = dict(brief)
    if not str(brief.get("audio_url") or "").startswith("http"):
        out["audio_fallback"] = {k: brief.get(k) for k in FALLBACK_FIELDS}
    elif "audio_fallback" not in brief:
        raise SystemExit("brief.json already points off-site and carries no audio_fallback; refusing")
    out.update({
        "audio_url": f"{p['url']}?v={render['sha256'][:8]}",
        "audio_duration_seconds": render["audio_duration_seconds"],
        "audio_file_size": render["audio_file_size"],
        "audio_chapters": render["audio_chapters"],
        "news_start_seconds": render["news_start_seconds"],
        "opinion_start_seconds": render["opinion_start_seconds"],
        "audio_voice": render["audio_voice"],
        "audio_voice_label": render["audio_voice_label"],
    })
    return out


def rollback_brief(brief: dict) -> dict:
    fb = brief.get("audio_fallback")
    if not isinstance(fb, dict) or not fb.get("audio_url"):
        raise SystemExit("brief.json carries no audio_fallback; nothing to roll back to")
    out = {k: v for k, v in brief.items() if k != "audio_fallback"}
    out.update(fb)
    return out


def edit_feed_item(xml: str, guid: str, url: str, length: int, duration_s: float, chapters_url: str) -> str:
    """Rewrite the one <item> whose guid is the episode's: enclosure, duration, chapters."""
    m = re.search(r"<item>(?:(?!</item>).)*?<guid[^>]*>" + re.escape(guid) + r"</guid>.*?</item>", xml, re.S)
    if not m:
        raise SystemExit(f"podcast feed has no item with guid {guid}")
    item = m.group(0)
    new = re.sub(r'<enclosure url="[^"]*" length="\d+"', f'<enclosure url="{url}" length="{length}"', item, count=1)
    new = re.sub(r"<itunes:duration>[^<]*</itunes:duration>",
                 f"<itunes:duration>{_itunes_duration(duration_s)}</itunes:duration>", new, count=1)
    new = re.sub(r'<podcast:chapters url="[^"]*"', f'<podcast:chapters url="{chapters_url}"', new, count=1)
    return xml[:m.start()] + new + xml[m.end():]


def edit_overrides(overrides: dict, guid: str, fields: dict | None) -> dict:
    out = dict(overrides)
    if fields is None:
        out.pop(guid, None)
    else:
        out[guid] = {k: fields[k] for k in OVERRIDE_FIELDS}
    return out


def _write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--render", type=Path, help="<stem>.render.json from scripts/onair_human.py")
    ap.add_argument("--execute", action="store_true", help="really upload and edit (default: print the plan)")
    ap.add_argument("--edit-only", action="store_true", help="edit the repo files without uploading")
    ap.add_argument("--rollback", action="store_true")
    a = ap.parse_args(argv)
    if in_ci():
        print("refusing to run in CI", file=sys.stderr)
        return 2

    brief = json.loads(BRIEF.read_text(encoding="utf-8"))
    guid = str(brief.get("id") or "")
    overrides = json.loads(EPISODE_OVERRIDES.read_text(encoding="utf-8")) if EPISODE_OVERRIDES.exists() else {}
    xml = FEED.read_text(encoding="utf-8")

    if a.rollback:
        nb = rollback_brief(brief)
        clean = nb["audio_url"].split("?")[0]
        site = os.environ.get("PODCAST_SITE_URL", "https://news.voidvision.org").rstrip("/")
        full = clean if clean.startswith("http") else f"{site}{clean}"
        nx = edit_feed_item(xml, guid, full, int(nb["audio_file_size"]), float(nb["audio_duration_seconds"]),
                            full[:-4] + ".chapters.json")
        no = edit_overrides(overrides, guid, None)
        print(f"rollback: brief.json -> {nb['audio_url']} ({nb['audio_voice_label']}); feed item {guid} -> {full}")
        if a.execute:
            _write_json(BRIEF, nb)
            FEED.write_text(nx, encoding="utf-8")
            _write_json(EPISODE_OVERRIDES, no)
            print("written; commit brief.json, podcast-world.xml and the override by PR")
        return 0

    if not a.render:
        ap.error("--render is required")
    render = json.loads(a.render.read_text(encoding="utf-8"))
    if render.get("brief_id") and render["brief_id"] != guid:
        raise SystemExit(f"the render is of brief {render['brief_id']}, brief.json is {guid}")
    p = plan(render, brief.get("edition") or "world")
    data = p["mp3"].read_bytes()
    if hashlib.sha256(data).hexdigest() != render["sha256"] or len(data) != render["audio_file_size"]:
        raise SystemExit("the MP3 on disk is not the one the render recorded")
    for cmd in p["uploads"]:
        print("  " + " ".join(shlex.quote(c) for c in cmd))
    nb = edit_brief(brief, render, p)
    nx = edit_feed_item(xml, guid, p["url"], render["audio_file_size"], render["audio_duration_seconds"], p["chapters_url"])
    no = edit_overrides(overrides, guid, nb)
    print(f"brief.json -> {nb['audio_url']}, {nb['audio_duration_seconds']}s, {nb['audio_file_size']} B, "
          f"{nb['audio_voice_label']!r}; feed item {guid}; override {EPISODE_OVERRIDES.relative_to(ROOT)}")
    if not a.execute:
        print("plan only (pass --execute)")
        return 0
    if not a.edit_only:
        for cmd in p["uploads"]:
            r = subprocess.run(cmd, cwd=str(p["mp3"].parent))
            if r.returncode != 0:
                print(f"upload failed: {cmd[:6]}", file=sys.stderr)
                return 1
    status, h = head(p["url"])
    size = int(h.get("content-length", "0") or 0)
    cors = h.get("access-control-allow-origin")
    print(f"  HEAD {p['url']} -> {status} {h.get('content-type')} {size} B, CORS {cors}")
    if status != 200 or size != render["audio_file_size"]:
        print("the public URL does not serve this MP3; repo files left unchanged", file=sys.stderr)
        return 1
    if not cors:
        print("WARNING: no Access-Control-Allow-Origin; the site's player (crossOrigin=anonymous) "
              "will not play it until the bucket CORS policy is set", file=sys.stderr)
    _write_json(BRIEF, nb)
    FEED.write_text(nx, encoding="utf-8")
    _write_json(EPISODE_OVERRIDES, no)
    print("written; commit brief.json, podcast-world.xml and the override by PR")
    return 0


if __name__ == "__main__":
    sys.exit(main())
