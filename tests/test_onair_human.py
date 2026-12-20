"""On Air read by a person: the recorded-takes engine, the label, the R2 publish. No TTS, no take.

    python tests/test_onair_human.py

Every WAV here is a synthetic tone written into a temp folder; no recording
of anyone is read or written.

Checks:
  H-01  the hub's export parses as a dict or a list; non-adjacent or doubled cues are refused
  H-02  HumanEngine returns the take for a line's first cue and reports the rest joined;
        coverage counts joined cues; a missing take fails its cue
  H-03  synthesize_with_fallback accepts a joined read and needs TITLE/CLOSE covered
  H-04  the human voice chain skips the spectral gate and the house EQ; Kokoro's keeps them
  H-05  the engine refuses to run in CI, and the wrapper refuses CI and any --out inside git
  H-06  ShowResult's label defaults to "Two voices"; produce_show with the human engine
        labels "Read by void's founder", names one voice, and drops joined cues
  H-07  publish: brief.json edit keeps the Kokoro fields as audio_fallback; rollback restores
        them exactly; the feed item is rewritten in place and back
  H-08  the feed generator keeps an R2 enclosure with no local MP3, refuses any other remote,
        and applies the per-episode override
"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "scripts"))

import numpy as np  # noqa: E402

from briefing import onair_human as H  # noqa: E402
from briefing import onair_producer as P  # noqa: E402
from briefing import podcast_feed_generator as F  # noqa: E402
from briefing.tts_engines import TurnSpec, EngineResult, synthesize_with_fallback  # noqa: E402

failures: list[str] = []
FIXTURE = ROOT / "tests" / "fixtures" / "onair_show_2026-11-07.txt"


def check(cond: bool, msg: str) -> None:
    print(f"  [{'ok' if cond else 'FAIL'}] {msg}")
    if not cond:
        failures.append(msg)


def tone(path: Path, seconds: float, sr: int = 48000, freq: float = 180.0, lead: float = 0.3) -> None:
    """A voiced-ish synthetic take: silence, a tone with a few harmonics, silence."""
    n = int(seconds * sr)
    t = np.arange(n) / sr
    x = sum(np.sin(2 * math.pi * freq * k * t) / k for k in (1, 2, 3, 5)) * 0.2
    x *= 1 + 0.3 * np.sin(2 * math.pi * 3 * t)
    x[: int(lead * sr)] = 0
    x[-int(lead * sr):] = 0
    pcm = np.clip(x * 32767, -32768, 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)


def write_export(d: Path, groups: list[list[int]], secs: float = 1.6, as_list: bool = False) -> Path:
    lines = {}
    for g in groups:
        lid = f"L{g[0]:02d}"
        tone(d / f"{lid}.wav", secs + 0.6 * (len(g) - 1))
        lines[lid] = {"wav": f"{lid}.wav", "cues": g,
                      "extent": {"start_s": 0.3, "end_s": secs + 0.6 * (len(g) - 1) - 0.3}}
    doc = {"lines": [dict(v, id=k) for k, v in lines.items()] if as_list else lines}
    p = d / "export.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def export_parsing(tmp: Path) -> None:
    p = write_export(tmp, [[0], [1, 2], [3]])
    lines, _ = H.load_export(p)
    check([ln.cues for ln in lines] == [[0], [1, 2], [3]] and lines[1].wav.is_absolute(),
          "H-01 a dict export parses, wav paths resolve against the export")
    q = tmp / "list"
    q.mkdir()
    lines, _ = H.load_export(write_export(q, [[0], [1]], as_list=True))
    check([ln.id for ln in lines] == ["L00", "L01"], "H-01 a list export parses")
    for bad, why in (({"lines": {"a": {"wav": "a.wav", "cues": [1, 3]}}}, "non-adjacent"),
                     ({"lines": {"a": {"wav": "a.wav", "cues": [1]}, "b": {"wav": "b.wav", "turns": [1]}}}, "doubled")):
        try:
            H.parse_export(bad, tmp)
            check(False, f"H-01 a {why} cue list is refused")
        except H.ExportError:
            check(True, f"H-01 a {why} cue list is refused")


def engine(tmp: Path) -> None:
    d = tmp / "eng"
    d.mkdir()
    p = write_export(d, [[0], [1, 2], [3]])
    eng = H.HumanEngine(p)
    ok, why = eng.available()
    check(ok, f"H-02 the engine is available with every take on disk ({why})")
    turns = [TurnSpec(idx=i, role="A", text="x") for i in range(4)]
    res = eng.synthesize_batch(turns, deadline_s=0)
    check(sorted(res.audio) == [0, 1, 3] and res.joined == {2: 1}, f"H-02 takes for 0,1,3; 2 joined into 1 ({res.joined})")
    check(res.coverage(turns) == 1.0, f"H-02 coverage counts the joined cue ({res.coverage(turns):.2f})")
    seg = res.audio[1]
    check(abs(len(seg) - (2.2 - 0.6 + H.HEAD_PAD_S * 1000 / 1000 + H.TAIL_PAD_S) * 1000) < 30,
          f"H-02 the take is cut to its speech extent plus the pads ({len(seg)} ms)")
    (d / "L03.wav").unlink()
    eng2 = H.HumanEngine(p)
    check(not eng2.available()[0], "H-02 a missing take makes the engine unavailable")
    res2 = eng2.synthesize_batch(turns, deadline_s=0)
    check(3 in res2.failed and res2.coverage(turns) == 0.75, "H-02 a missing take fails its cue only")

    # H-03
    tone(d / "L03.wav", 1.6)
    eng3 = H.HumanEngine(p)
    got = synthesize_with_fallback(turns, engines=[eng3], required={0, 2}, min_coverage=0.98)
    check(got is not None and got.engine == "human", "H-03 a joined read covers the show, a joined TITLE line counts")
    r = EngineResult(engine="x", audio={0: object()}, joined={1: 5})
    check(r.covered() == {0}, "H-03 a cue joined into a missing host is not covered")


def chain() -> None:
    sr = P.SR
    t = np.arange(sr * 2) / sr
    x = 0.1 * np.sin(2 * math.pi * 200 * t)
    calls = []
    orig_gate, orig_eq = P.spectral_gate, P.S.voice_house_eq
    P.spectral_gate = lambda y: (calls.append("gate"), y)[1]
    P.S.voice_house_eq = lambda y: (calls.append("eq"), y)[1]
    try:
        P.voice_chain(x, human=True)
        human_calls = list(calls)
        calls.clear()
        P.voice_chain(x)
        tts_calls = list(calls)
    finally:
        P.spectral_gate, P.S.voice_house_eq = orig_gate, orig_eq
    check(human_calls == [], f"H-04 a human take gets no spectral gate and no house EQ ({human_calls})")
    check(tts_calls == ["gate", "eq"], f"H-04 a Kokoro line keeps both ({tts_calls})")


CI_VARS = ("CI", "GITHUB_ACTIONS", "BUILDKITE", "GITLAB_CI")


class env:
    """Run a block as if local (no CI variables), or as CI; restores after."""
    def __init__(self, ci: bool):
        self.ci = ci

    def __enter__(self):
        self.saved = {k: os.environ.pop(k) for k in CI_VARS if k in os.environ}
        if self.ci:
            os.environ["CI"] = "true"

    def __exit__(self, *exc):
        for k in CI_VARS:
            os.environ.pop(k, None)
        os.environ.update(self.saved)


def custody(tmp: Path) -> None:
    import onair_human as W
    (tmp / "ci").mkdir()
    p = write_export(tmp / "ci", [[0]])
    with env(ci=True):
        check(not H.HumanEngine(p).available()[0], "H-05 the engine refuses to run in CI")
        why = W.guard(tmp / "out") or ""
        check("CI" in why, "H-05 the wrapper refuses CI")
    check(W.guard(ROOT / "out-test") is not None, "H-05 the wrapper refuses an --out inside this working copy")
    check(W.guard(ROOT / "frontend" / "public" / "audio" / "world") is not None,
          "H-05 ... including frontend/public/audio")
    check(W.guard(tmp / "out") is None, "H-05 a temp folder outside git is allowed")


def produce(tmp: Path) -> None:
    r = P.ShowResult(audio_url="x", duration_seconds=1.0, file_size=1, news_start_seconds=1.0,
                     opinion_start_seconds=None, chapters=[], engine="kokoro", voices="kokoro:a+b")
    check(r.as_row_fields()["audio_voice_label"] == "Two voices", "H-06 the default label is unchanged (Two voices)")
    # The render encodes an MP3, which needs ffmpeg. The gate's build-check
    # job has none (only radio-audio installs it), so there the render is
    # skipped out loud; everywhere ffmpeg exists it runs (2026-12-05).
    import shutil
    if not shutil.which("ffmpeg"):
        print("  [skip] H-06 produce_show render: no ffmpeg on this runner")
        return
    from briefing.onair_show import parse_show
    show = parse_show(FIXTURE.read_text(encoding="utf-8"))
    cues = P.build_cues(show, None)
    lead = [c.idx for c in cues if c.kind == "LEAD"]
    groups, i = [], 0
    while i < len(cues):
        if i == lead[1]:
            groups.append([i, i + 1])     # one sentence the template split, read whole
            i += 2
        else:
            groups.append([i])
            i += 1
    d = tmp / "show"
    d.mkdir()
    p = write_export(d, groups, secs=1.2)
    out = tmp / "render"
    when = __import__("datetime").datetime(2026, 11, 7, 9, 7, tzinfo=__import__("datetime").timezone.utc)
    os.environ.pop("DISABLE_AUDIO", None)
    res = P.produce_show(show, None, "world", engines=[H.HumanEngine(p)], out_dir=out, date=when, label="human")
    check(res is not None, "H-06 produce_show renders a read from synthetic takes")
    if res is None:
        return
    row = res.as_row_fields()
    check(row["audio_voice_label"] == "Read by void's founder", f"H-06 the label names the reader ({row['audio_voice_label']!r})")
    check(row["audio_voice"] == "human:founder", f"H-06 one voice named ({row['audio_voice']})")
    check((out / "2026-11-07-am.mp3").exists() and (out / "2026-11-07-am.chapters.json").exists(),
          "H-06 the MP3 and its chapters land in --out, named by the edition (am)")
    check(any(c.get("kind") == "opinion" for c in res.chapters), "H-06 the chapters are the producer's (Void Opinion present)")


def publish(tmp: Path) -> None:
    import onair_publish_human as PUB
    brief = json.loads((ROOT / "frontend" / "public" / "data" / "brief.json").read_text(encoding="utf-8"))
    if str(brief.get("audio_url") or "").startswith("http"):
        brief = PUB.rollback_brief(brief)
    if not brief.get("audio_url"):
        # Today's episode is withdrawn by a correction (2026-12-16: every audio
        # field cleared, `audio_withdrawn`), so there is no Kokoro render to keep
        # as the fallback and rollback rightly refuses. The round trip is about
        # the edit, not today's data: give it a Kokoro episode to replace.
        brief = dict(brief, audio_url="/audio/world/2026-12-05-pm.mp3?v=0123abcd",
                     audio_duration_seconds=640.0, audio_file_size=10_000_000,
                     audio_chapters=[{"startTime": 0.0, "title": "Today"}],
                     news_start_seconds=38.0, opinion_start_seconds=430.0,
                     audio_voice="kokoro:af_aoede+am_puck", audio_voice_label="Void News",
                     audio_withdrawn=None)
    render = {"sha256": "ab" * 32, "audio_duration_seconds": 701.2, "audio_file_size": 11_000_000,
              "audio_chapters": [{"startTime": 0.0, "title": "Today"}], "news_start_seconds": 40.0,
              "opinion_start_seconds": 450.0, "audio_voice": "human:founder", "audio_voice_label": "Read by void's founder",
              "mp3": str(tmp / "2026-12-05-am.mp3"), "chapters_file": str(tmp / "2026-12-05-am.chapters.json")}
    p = PUB.plan(render, "world")
    check(p["url"] == f"{PUB.PUBLIC_BASE}/onair/world/2026-12-05-am.mp3", f"H-07 the public URL ({p['url']})")
    check(all("--remote" in c and c[c.index("put") + 1].startswith(PUB.BUCKET + "/") for c in p["uploads"]),
          "H-07 every upload names the bucket and --remote")
    nb = PUB.edit_brief(brief, render, p)
    check(nb["audio_url"].startswith(p["url"] + "?v=") and nb["audio_voice_label"] == "Read by void's founder",
          "H-07 brief.json points at R2 with the reader's label")
    check(nb["audio_fallback"]["audio_url"] == brief["audio_url"], "H-07 the Kokoro fields are kept as audio_fallback")
    back = PUB.rollback_brief(nb)
    check(all(back.get(k) == brief.get(k) for k in PUB.FALLBACK_FIELDS) and "audio_fallback" not in back,
          "H-07 rollback restores every audio field exactly")
    xml = (ROOT / "frontend" / "public" / "podcast-world.xml").read_text(encoding="utf-8")
    guid = str(brief["id"])
    if f">{guid}</guid>" in xml and PUB.PUBLIC_BASE in xml:
        # the committed feed is already published (a recorded read is live): start from its rolled-back form,
        # which is what a fresh publish edits
        k = F.SITE_URL + brief["audio_url"].split("?")[0]
        xml = PUB.edit_feed_item(xml, guid, k, int(brief["audio_file_size"]), float(brief["audio_duration_seconds"]),
                                 k[:-4] + ".chapters.json")
    if f">{guid}</guid>" in xml:
        nx = PUB.edit_feed_item(xml, guid, p["url"], 11_000_000, 701.2, p["chapters_url"])
        check(p["url"] in nx and nx.count("<item>") == xml.count("<item>") and "<itunes:duration>11:41<" in nx,
              "H-07 the feed item is rewritten in place (enclosure, duration)")
        old = brief["audio_url"].split("?")[0]
        full = F.SITE_URL + old
        rx = PUB.edit_feed_item(nx, guid, full, int(brief["audio_file_size"]), float(brief["audio_duration_seconds"]),
                                full[:-4] + ".chapters.json")
        check(rx == xml, "H-07 the rollback restores the feed byte for byte")
    else:
        check(True, "H-07 today's episode is not in the committed feed (skipped)")


def feed(tmp: Path) -> None:
    rows = [{"id": "r1", "audio_url": "https://audio.voidvision.org/onair/world/x.mp3?v=1"},
            {"id": "r2", "audio_url": "https://elsewhere.example/x.mp3"},
            {"id": "r3", "audio_url": "/audio/world/none-such.mp3"}]
    kept = F._playable(rows, "world")
    check([r["id"] for r in kept] == ["r1"], f"H-08 only the R2 enclosure survives without a local file ({[r['id'] for r in kept]})")
    ov = tmp / "ov.json"
    ov.write_text(json.dumps({"r3": {"audio_url": "https://audio.voidvision.org/onair/world/r3.mp3?v=2",
                                     "audio_duration_seconds": 700, "audio_file_size": 5,
                                     "audio_chapters": [], "audio_voice": "human:founder",
                                     "audio_voice_label": "Read by void's founder"}}), encoding="utf-8")
    rows2 = [dict(r) for r in rows]
    notes = F.apply_episode_overrides(rows2, ov)
    check(len(notes) == 1 and rows2[2]["audio_url"].startswith("https://audio.voidvision.org/")
          and rows2[0] == rows[0], "H-08 the override moves only its episode's audio fields")
    committed = json.loads(F.EPISODE_OVERRIDES.read_text(encoding="utf-8"))
    check(isinstance(committed, dict), "H-08 the committed override file is a JSON object")
    xml = F._build_feed("world", [dict(rows2[2], created_at="",
                                       tldr_text="x", tldr_headline="y",
                                       audio_chapters=[{"startTime": 0, "title": "t"}])]).decode("utf-8")
    check('url="https://audio.voidvision.org/onair/world/r3.mp3"' in xml and "r3.chapters.json" in xml,
          "H-08 the R2 enclosure and its chapters URL are written as is")


def main() -> int:
    print("On Air read by a person")
    with env(ci=False), tempfile.TemporaryDirectory(prefix="void-human-test-") as t:
        tmp = Path(t)
        export_parsing(tmp)
        engine(tmp)
        chain()
        custody(tmp)
        feed(tmp)
        publish(tmp)
        produce(tmp)
    if failures:
        print(f"\nFAILED {len(failures)}")
        return 1
    print("\nall passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
