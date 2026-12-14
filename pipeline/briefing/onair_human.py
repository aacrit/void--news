"""On Air read by a person: the recording hub's kept takes as a TTS engine.

    export.json (the recording hub, local only)  ->  HumanEngine  ->  produce_show(engines=[...])

The hub exports one entry per recorded LINE. A line is one producer cue, or
two adjacent cues the reader took in one breath (the template splits a
sentence across turns; one voice reads it whole). Each entry names its WAV,
the cue indexes it covers (``onair_producer.build_cues`` numbering) and the
speech extent inside the take. The engine hands produce_show the take for
the first cue of each line and reports the rest as joined, so the timeline,
score, ducking, loudness and chapters are the producer's, unchanged.

CUSTODY. The takes are the founder's real voice. They live on the local
disk only (C:/void-takes); nothing here copies, uploads or commits them,
and this module refuses to run in CI. The repo carries the engine and its
tests (synthetic WAVs); never a take, never a render.

Accepted export shape (tolerant, the hub's writer is built in parallel):

    {"lines": {"<line id>": {"wav": "<path, absolute or relative to export.json>",
                             "cues": [4, 5],                     # or turns / source_turns / turn_indexes
                             "extent": {"start_s": 0.31, "end_s": 7.92}}},   # or "speech"
     "voice_label": "Read by void's founder"}                     # optional
    "lines" may also be a list of such objects carrying "id".
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from briefing.tts_engines import EngineResult, TurnSpec, PYDUB_AVAILABLE
except ImportError:  # pragma: no cover
    from pipeline.briefing.tts_engines import EngineResult, TurnSpec, PYDUB_AVAILABLE  # type: ignore

try:
    from pydub import AudioSegment
except ImportError:  # pragma: no cover
    AudioSegment = None  # type: ignore

HUMAN_VOICE_LABEL = "Read by void's founder"
CUSTODY_TAG = "void-custody"          # ID3 TXXX description on every human render
CUSTODY_VALUE = "human"
HEAD_PAD_S = 0.05                     # kept before the speech extent (the onset's breath)
TAIL_PAD_S = 0.12                     # kept after it (the decay)
FADE_MS = 8

_IDX_KEYS = ("cues", "cue_idx", "cue_indexes", "turns", "source_turns", "turn_indexes", "source_turn_indexes")
_WAV_KEYS = ("wav", "path", "file", "audio")
_EXTENT_KEYS = ("extent", "speech", "speech_extent")


class ExportError(ValueError):
    pass


def in_ci() -> bool:
    return any(os.environ.get(k, "").strip().lower() not in ("", "0", "false")
               for k in ("CI", "GITHUB_ACTIONS", "BUILDKITE", "GITLAB_CI"))


@dataclass
class HumanLine:
    id: str
    wav: Path
    cues: list[int]
    start_s: float | None = None
    end_s: float | None = None
    text: str | None = None


def _first(d: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return None


def parse_export(doc: dict, base: Path) -> tuple[list[HumanLine], dict]:
    raw = doc.get("lines")
    if isinstance(raw, dict):
        items = [dict(v, id=v.get("id", k)) for k, v in raw.items()]
    elif isinstance(raw, list):
        items = [dict(v) for v in raw]
    else:
        raise ExportError("export has no 'lines'")
    lines: list[HumanLine] = []
    for it in items:
        lid = str(it.get("id") or "")
        wav = _first(it, _WAV_KEYS)
        idx = _first(it, _IDX_KEYS)
        if not lid or not wav or idx is None:
            raise ExportError(f"line {lid or '?'}: needs an id, a wav and its cue indexes")
        idx = [int(i) for i in (idx if isinstance(idx, list) else [idx])]
        if sorted(idx) != list(range(min(idx), max(idx) + 1)):
            raise ExportError(f"line {lid}: cues {idx} are not adjacent")
        ext = _first(it, _EXTENT_KEYS) or {}
        start = ext.get("start_s", it.get("speech_start_s"))
        end = ext.get("end_s", it.get("speech_end_s"))
        p = Path(wav)
        lines.append(HumanLine(id=lid, wav=p if p.is_absolute() else (base / p), cues=sorted(idx),
                               start_s=float(start) if start is not None else None,
                               end_s=float(end) if end is not None else None, text=it.get("text")))
    seen: dict[int, str] = {}
    for ln in lines:
        for i in ln.cues:
            if i in seen:
                raise ExportError(f"cue {i} is in both {seen[i]} and {ln.id}")
            seen[i] = ln.id
    meta = {k: v for k, v in doc.items() if k != "lines"}
    return lines, meta


def load_export(path: Path | str) -> tuple[list[HumanLine], dict]:
    path = Path(path)
    return parse_export(json.loads(path.read_text(encoding="utf-8")), path.parent)


def cut(seg, start_s: float | None, end_s: float | None):
    """The take cropped to its speech extent plus a breath either side, with
    click-free edges."""
    n = len(seg)
    a = 0 if start_s is None else max(0, int((start_s - HEAD_PAD_S) * 1000))
    b = n if end_s is None else min(n, int((end_s + TAIL_PAD_S) * 1000))
    if b <= a:
        raise ExportError(f"empty extent {start_s}..{end_s} in a {n} ms take")
    return seg[a:b].fade_in(FADE_MS).fade_out(FADE_MS)


@dataclass
class HumanEngine:
    """A TtsEngine (tts_engines.TtsEngine) that returns recorded takes."""
    export_path: Path
    voice_label: str = HUMAN_VOICE_LABEL
    reader: str = "founder"
    name: str = "human"
    human: bool = True
    single_voice: bool = True
    lines: list[HumanLine] = field(default_factory=list)

    def __post_init__(self):
        self.export_path = Path(self.export_path)

    def _load(self) -> None:
        if not self.lines:
            self.lines, meta = load_export(self.export_path)
            if meta.get("voice_label"):
                self.voice_label = str(meta["voice_label"])

    def available(self) -> tuple[bool, str]:
        if in_ci():
            return False, "a recorded read is never produced in CI (custody)"
        if not PYDUB_AVAILABLE:
            return False, "pydub not installed"
        if not self.export_path.is_file():
            return False, f"no export at {self.export_path}"
        try:
            self._load()
        except (ExportError, ValueError, OSError) as e:
            return False, f"export unreadable: {e}"
        missing = [ln.id for ln in self.lines if not ln.wav.is_file()]
        if missing:
            return False, f"{len(missing)} take(s) missing, e.g. {missing[:3]}"
        return True, f"{len(self.lines)} lines"

    def voice_id(self, role) -> str:
        return self.reader

    def synthesize_batch(self, turns: list[TurnSpec], *, deadline_s: float = 0) -> EngineResult:
        self._load()
        res = EngineResult(engine=self.name)
        want = {t.idx for t in turns}
        by_first = {ln.cues[0]: ln for ln in self.lines}
        for t in turns:
            ln = by_first.get(t.idx)
            if ln is None:
                continue
            extra = [i for i in ln.cues if i not in want]
            if extra:
                res.failed[t.idx] = f"{ln.id} covers cues {extra} the show does not have"
                continue
            try:
                seg = AudioSegment.from_file(str(ln.wav))
                res.audio[t.idx] = cut(seg, ln.start_s, ln.end_s)
            except Exception as e:  # noqa: BLE001 - one bad take fails its line, not the show
                res.failed[t.idx] = f"{ln.id}: {e}"
                continue
            for i in ln.cues[1:]:
                res.joined[i] = t.idx
        for t in turns:
            if t.idx not in res.covered() and t.idx not in res.failed:
                res.failed[t.idx] = "no take"
        res.timing = {"lines": len(self.lines), "joined": len(res.joined)}
        return res
