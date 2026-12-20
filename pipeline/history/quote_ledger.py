"""Which History quotations are verified against a source text we hold.

A quotation is VERIFIED when its words occur, in order, in a stored ledger
extract for its event (`data/history/evidence/<slug>/extracts/*.txt`), after
normalising case, punctuation and quotation marks. That is the only evidence
the repository holds that the words were said: the event YAML is a record
someone wrote, and H-01 checking a script against it is the YAML agreeing
with itself.

CEO decision, 2026-10-03 (rev 86 WS-H): until an event has a ledger, its
quotations are WITHDRAWN from the served page, not labelled. So:

- an event with a PUBLISHED thesis is held to the thesis checks (T-01..T-22)
  and is left exactly as it is;
- every other event has each `primary_source_excerpts` entry, each
  perspective's `notable_quotes`, and each line its script reads in the
  document voice, kept only when verified. With no ledger, nothing is.

The audio is not touched: an episode that speaks a withdrawn quotation is
listed by `scripts_speaking_withdrawn()` and re-rendered by a person, never
silently.

`tests/test_history_quote_ledger.py` uses the same matching, and fails when
the served `history.json` or a served script carries an unverified quotation
for an event without a published thesis.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "data" / "history" / "evidence"
THESES = ROOT / "data" / "history" / "theses"


def norm_words(text: str, pdf_z_quote: bool = False) -> list[str]:
    if pdf_z_quote:
        # Some ICTY PDFs print an opening quotation mark as "z"; the extract
        # header records it when it happens.
        text = re.sub(r"\bz(?=[A-Z])", " ", text)
    text = text.lower().replace("’", "'").replace("'", "")
    return re.findall(r"[a-z0-9]+", text)


@lru_cache(maxsize=None)
def load_extracts(slug: str) -> tuple[tuple[str, ...], ...]:
    out = []
    for f in sorted((EVIDENCE / slug / "extracts").glob("*.txt")):
        raw = f.read_text(encoding="utf-8")
        out.append(tuple(norm_words(raw, pdf_z_quote="quotation mark as z" in raw)))
    return tuple(out)


def contains(hay, needle) -> bool:
    n = len(needle)
    hay = list(hay)
    needle = list(needle)
    return any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def verified(slug: str, text: str) -> bool:
    """True when the quotation's words occur, in order, in a stored extract."""
    words = norm_words(text or "")
    if not words:
        return False
    return any(contains(e, words) for e in load_extracts(slug))


@lru_cache(maxsize=None)
def published_theses() -> frozenset[str]:
    """Slugs whose thesis front matter says `status: published`."""
    out = set()
    for f in THESES.glob("*.md"):
        raw = f.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---", raw, re.S)
        if not m:
            continue
        try:
            front = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            continue
        if front.get("status") == "published":
            out.add(f.stem)
    return frozenset(out)


def held_to_ledger(slug: str) -> bool:
    """True for an event whose quotations must be verified to be served."""
    return slug not in published_theses()


def filter_event(doc: dict) -> tuple[list[dict], list[list[dict]], list[str]]:
    """(excerpts kept, notable_quotes kept per perspective, withdrawn labels)."""
    slug = doc.get("slug") or ""
    excerpts = doc.get("primary_source_excerpts") or []
    persp = [p.get("notable_quotes") or [] for p in doc.get("perspectives") or []]
    if not held_to_ledger(slug):
        return list(excerpts), [list(q) for q in persp], []
    withdrawn: list[str] = []
    kept_ex = []
    for q in excerpts:
        if verified(slug, q.get("text", "")):
            kept_ex.append(q)
        else:
            withdrawn.append(f"primary_source_excerpts: {q.get('author', '?')}: {str(q.get('text'))[:60]}")
    kept_p = []
    for qs in persp:
        keep = []
        for q in qs:
            if verified(slug, q.get("text", "")):
                keep.append(q)
            else:
                withdrawn.append(f"notable_quotes: {q.get('speaker', '?')}: {str(q.get('text'))[:60]}")
        kept_p.append(keep)
    return kept_ex, kept_p, withdrawn


# A narration line that exists only to hand over to the quotation after it:
# "Mandela put the argument this way, in nineteen ninety four." With the
# quotation gone it would introduce nothing, so it goes with it.
_LEAD_IN = re.compile(
    r"(\bthis\b|\bthese words\b|\bthis way\b|\bas follows\b|\bplainly\b|\bin full\b"
    r"|\bown words\b|\bone line\b|\bone sentence\b|\bthree words\b|\bin two words\b|:)"
    r"[^.]{0,60}[.:]?\s*$|^here (?:is|he is|she is|it is)\b", re.I)


def is_lead_in(line: str) -> bool:
    return bool(_LEAD_IN.search((line or "").strip()))


def filter_script_segments(slug: str, segments: list[dict]) -> tuple[list[dict], int, int]:
    """The exported script's segments with unverified document-voice lines
    withdrawn: (segments, quote lines withdrawn, lead-in lines withdrawn).

    A DOCUMENT segment exists to present its document, so one whose every
    quotation is withdrawn is withdrawn whole, narration and all. In an
    account or an aside only the quotation goes, and the narrator's line
    directly before it when that line is nothing but a hand-over to it.
    """
    if not held_to_ledger(slug):
        return segments, 0, 0
    out: list[dict] = []
    gone_q = gone_lead = 0
    for seg in segments:
        lines = seg.get("lines") or []
        quoted = [i for i, l in enumerate(lines) if (l.get("speaker") or "N") != "N"]
        if not quoted:
            out.append(seg)
            continue
        drop = {i for i in quoted if not verified(slug, lines[i].get("text", ""))}
        if not drop:
            out.append(seg)
            continue
        gone_q += len(drop)
        if seg.get("kind") == "DOCUMENT" and drop == set(quoted):
            gone_lead += sum(1 for l in lines if (l.get("speaker") or "N") == "N")
            continue
        for i in sorted(drop):
            j = i - 1
            if j >= 0 and j not in drop and (lines[j].get("speaker") or "N") == "N" \
                    and is_lead_in(lines[j].get("text", "")):
                drop.add(j)
                gone_lead += 1
        out.append(dict(seg, lines=[l for i, l in enumerate(lines) if i not in drop]))
    return out, gone_q, gone_lead


def scripts_speaking_withdrawn(scripts_dir: Path, events_dir: Path) -> dict[str, int]:
    """slug -> number of document-voice lines its episode speaks that the
    page no longer prints. These episodes are flagged, not re-rendered."""
    import sys
    sys.path.insert(0, str(ROOT / "pipeline"))
    from history.script_format import parse_script  # noqa: E402
    out: dict[str, int] = {}
    for path in sorted(scripts_dir.glob("*.txt")):
        slug = path.stem
        if not held_to_ledger(slug) or not (events_dir / f"{slug}.yaml").exists():
            continue
        sc = parse_script(path.read_text(encoding="utf-8"), slug)
        n = sum(1 for seg in sc.segments for l in seg.lines
                if l.speaker != "N" and not verified(slug, l.text))
        if n:
            out[slug] = n
    return out


# --------------------------------------------------------------------------
# The register and the ratchet (CEO, 2026-12-17: "Report, then ratchet").
#
# Two classes of quotation were outside the withdrawal above:
#
# - quotations inside a perspective's NARRATIVE prose. The page prints the
#   narrative whole, and nothing compared the words between its double
#   quotation marks with the ledger. A quotation here is a span between two
#   straight double quotation marks; single quotation marks in the narratives
#   are nested quotations or nicknames (11 spans on 2026-12-17), never a
#   quotation of their own. A one-word span ("genocide") is registered too:
#   telling a term from a quotation is a reading, not a rule, so every span
#   is listed and its word count is a column.
# - document-voice lines a History episode still SPEAKS after the page
#   withdrew them (`filter_script_segments`). The audio is frozen, so these
#   are listed, not re-rendered.
#
# `python3 -m pipeline.history.quote_ledger report` writes the register
# (docs/data/history-quotes.csv). The baseline (docs/data/
# history-quotes-baseline.json) holds the id of every unverified narrative
# quotation and every withdrawn line still spoken, as they stood when it was
# written; tests/test_history_quote_ledger.py fails when either set gains an
# id the baseline does not carry. Shrinking is always allowed, and
# `--lower-baseline` writes the smaller set (it refuses to add an id).
# --------------------------------------------------------------------------
import csv
import hashlib
import json
from collections import Counter

EVENTS = ROOT / "data" / "history" / "events"
SCRIPTS = ROOT / "data" / "history" / "scripts"
AUDIO_MANIFEST = ROOT / "frontend" / "public" / "data" / "history-audio.json"
REGISTER = ROOT / "docs" / "data" / "history-quotes.csv"
BASELINE = ROOT / "docs" / "data" / "history-quotes-baseline.json"

NARRATIVE = "narrative_unverified"
SPOKEN = "spoken_withdrawn"
REGISTER_WORDS = 12

_DOUBLE_QUOTED = re.compile(r'"([^"\n]+)"')


@lru_cache(maxsize=None)
def _extract_names(slug: str) -> tuple[str, ...]:
    return tuple(f.name for f in sorted((EVIDENCE / slug / "extracts").glob("*.txt")))


def extract_of(slug: str, text: str) -> str | None:
    """The file name of the first stored extract that carries the quotation."""
    words = norm_words(text or "")
    if not words:
        return None
    for name, e in zip(_extract_names(slug), load_extracts(slug)):
        if contains(e, words):
            return name
    return None


def narrative_quotations(doc: dict) -> list[tuple[str, str]]:
    """(perspective viewpoint, quoted span) for every double-quoted span in
    every perspective narrative of an event."""
    out = []
    for p in doc.get("perspectives") or []:
        for m in _DOUBLE_QUOTED.finditer(p.get("narrative") or ""):
            if norm_words(m.group(1)):
                out.append((str(p.get("viewpoint") or "?"), m.group(1).strip()))
    return out


def quote_id(slug: str, where: str, text: str) -> str:
    """Stable across reordering and punctuation: event, place, words."""
    key = f"{slug}|{where}|{' '.join(norm_words(text))}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _clip(text: str, n: int = REGISTER_WORDS) -> str:
    words = " ".join(text.split()).split(" ")
    return " ".join(words) if len(words) <= n else " ".join(words[:n]) + " ..."


def _withdrawn_audio() -> frozenset[str]:
    if not AUDIO_MANIFEST.exists():
        return frozenset()
    eps = json.loads(AUDIO_MANIFEST.read_text(encoding="utf-8")).get("episodes") or {}
    return frozenset(s for s, e in eps.items() if e.get("audio_withdrawn"))


def register_rows(events_dir: Path = EVENTS, scripts_dir: Path = SCRIPTS,
                  audio_withdrawn: frozenset[str] | None = None) -> list[dict]:
    """One row per quotation: every double-quoted span of every perspective
    narrative, and every document-voice line of every episode script."""
    import sys
    sys.path.insert(0, str(ROOT / "pipeline"))
    from history.script_format import parse_script  # noqa: E402
    if audio_withdrawn is None:
        audio_withdrawn = _withdrawn_audio()
    rows: list[dict] = []
    for ev in sorted(events_dir.glob("*.yaml")):
        doc = yaml.safe_load(ev.read_text(encoding="utf-8")) or {}
        slug = doc.get("slug") or ev.stem
        thesis = "yes" if not held_to_ledger(slug) else "no"
        ledger = "yes" if load_extracts(slug) else "no"
        for viewpoint, text in narrative_quotations(doc):
            hit = extract_of(slug, text)
            rows.append({
                "slug": slug, "published_thesis": thesis, "ledger": ledger,
                "where": f"perspective narrative: {viewpoint}",
                "words": len(norm_words(text)), "quotation": _clip(text),
                "status": "verified" if hit else "not in any held extract",
                "extract": hit or "", "ratchet": NARRATIVE if not hit else "",
                "id": quote_id(slug, "narrative", text),
            })
        script = scripts_dir / f"{slug}.txt"
        if not script.exists():
            continue
        sc = parse_script(script.read_text(encoding="utf-8"), slug)
        for seg in sc.segments:
            for line in seg.lines:
                if line.speaker == "N":
                    continue
                hit = extract_of(slug, line.text)
                if hit:
                    status, ratchet = "verified", ""
                elif thesis == "yes":
                    status, ratchet = "not in any held extract (published thesis, served)", ""
                elif slug in audio_withdrawn:
                    status, ratchet = "withdrawn from page, episode audio withdrawn", SPOKEN
                else:
                    status, ratchet = "withdrawn from page but still spoken", SPOKEN
                rows.append({
                    "slug": slug, "published_thesis": thesis, "ledger": ledger,
                    "where": f"audio script line: {seg.kind}",
                    "words": len(norm_words(line.text)), "quotation": _clip(line.text),
                    "status": status, "extract": hit or "", "ratchet": ratchet,
                    "id": quote_id(slug, "script", line.text),
                })
    return rows


def ratchet_sets(rows: list[dict]) -> dict[str, Counter]:
    """id -> occurrences, per ratcheted class."""
    out = {NARRATIVE: Counter(), SPOKEN: Counter()}
    for r in rows:
        if r["ratchet"]:
            out[r["ratchet"]][r["id"]] += 1
    return out


def load_baseline(path: Path = BASELINE) -> dict[str, Counter]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k: Counter(raw.get(k) or {}) for k in (NARRATIVE, SPOKEN)}


def ratchet(current: dict[str, Counter], baseline: dict[str, Counter],
            labels: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """(failures, notes). A failure is an id, or an extra occurrence of one,
    that the baseline does not carry, or a class total above its baseline.
    A note says a class shrank and the baseline can be lowered."""
    labels = labels or {}
    fails, notes = [], []
    for k in (NARRATIVE, SPOKEN):
        cur, base = current.get(k, Counter()), baseline.get(k, Counter())
        for qid, n in sorted(cur.items()):
            if n > base.get(qid, 0):
                fails.append(f"{k}: new {qid} {labels.get(qid, '')}".rstrip())
        if sum(cur.values()) > sum(base.values()):
            fails.append(f"{k}: {sum(cur.values())} above the baseline's {sum(base.values())}")
        gone = sum((base - cur).values())
        if gone:
            notes.append(f"{k}: {gone} fewer than the baseline ({sum(cur.values())} of "
                         f"{sum(base.values())}); lower it with "
                         f"`python3 -m pipeline.history.quote_ledger report --lower-baseline`")
    return fails, notes


def write_register(rows: list[dict], path: Path = REGISTER) -> None:
    cols = ["slug", "published_thesis", "ledger", "where", "words", "quotation",
            "status", "extract", "ratchet", "id"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def write_baseline(current: dict[str, Counter], path: Path = BASELINE,
                   allow_growth: bool = False) -> dict[str, Counter]:
    """Write the baseline. With one on disk, only ids it carries survive
    (it can shrink, never grow) unless allow_growth."""
    if path.exists() and not allow_growth:
        base = load_baseline(path)
        current = {k: current[k] & base[k] for k in (NARRATIVE, SPOKEN)}
    blob = {
        "_comment": "Ratchet for tests/test_history_quote_ledger.py. Shrink-only: "
                    "python3 -m pipeline.history.quote_ledger report --lower-baseline",
        **{k: dict(sorted(current[k].items())) for k in (NARRATIVE, SPOKEN)},
        "totals": {k: sum(current[k].values()) for k in (NARRATIVE, SPOKEN)},
    }
    path.write_text(json.dumps(blob, indent=1) + "\n", encoding="utf-8")
    return current


def summarise(rows: list[dict]) -> dict[str, dict[str, int]]:
    """slug -> counts per class, for the audit summary."""
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        s = out.setdefault(r["slug"], Counter())
        kind = "narrative" if r["where"].startswith("perspective") else "script"
        s[f"{kind}_total"] += 1
        s[f"{kind}:{r['status']}"] += 1
    return out


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m pipeline.history.quote_ledger")
    ap.add_argument("mode", choices=["report"])
    ap.add_argument("--lower-baseline", action="store_true",
                    help="rewrite the baseline to the current sets (shrink only)")
    ap.add_argument("--init-baseline", action="store_true",
                    help="write a baseline that may grow (only when there is none, or a CEO decision)")
    a = ap.parse_args(argv)
    rows = register_rows()
    write_register(rows)
    cur = ratchet_sets(rows)
    nar = [r for r in rows if r["where"].startswith("perspective")]
    scr = [r for r in rows if r["where"].startswith("audio")]
    print(f"register: {REGISTER.relative_to(ROOT)}, {len(rows)} rows")
    print(f"narrative quotations: {len(nar)}, verified {sum(r['status'] == 'verified' for r in nar)}, "
          f"unverified {sum(cur[NARRATIVE].values())} in "
          f"{len({r['slug'] for r in nar if r['ratchet']})} events")
    for st, n in sorted(Counter(r["status"] for r in scr).items()):
        print(f"script document-voice lines: {st}: {n}")
    print(f"withdrawn but spoken (ratchet): {sum(cur[SPOKEN].values())} lines in "
          f"{len({r['slug'] for r in scr if r['ratchet']})} episodes")
    if a.init_baseline or a.lower_baseline:
        if a.init_baseline and BASELINE.exists():
            print("refused: a baseline exists; --lower-baseline can only shrink it")
            return 1
        kept = write_baseline(cur, allow_growth=a.init_baseline)
        print(f"baseline: {BASELINE.relative_to(ROOT)}, "
              + ", ".join(f"{k} {sum(v.values())}" for k, v in kept.items()))
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
