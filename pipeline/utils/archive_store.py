"""The printed archive on disk: monthly shards, one reader and one writer.

The archive (every `printed_stories` row, the /story pages' only source) was
one compact JSON array, `frontend/build-data/archive.json`. It reached 57 MB
on 2026-12-27, growing about 0.4 MB a day, and GitHub refuses a push carrying
any file over 100 MB, which would refuse the pipeline's whole data commit and
ship no edition (tests/test_feed_buildable.py). So it is split by month
(CEO 2026-12-27):

    build-data/archive/index.json     {"format": 1, "runs": [[shard, n], ...]}
    build-data/archive/2026-12.json   the rows printed in December, a compact
    build-data/archive/2026-11.json   JSON array in the exporter's own format
    ...                               (json.dumps(rows, ensure_ascii=False))
    build-data/archive/undated.json   a row whose printed_on is not YYYY-MM-DD

`runs` records the order: take n rows from that shard, then the next run. The
exporter writes printed_on DESC, so today that is one run per month, newest
first, but the index reproduces ANY order exactly, so reading the shards back
gives the array the writer was handed, row for row. Every reader goes through
`load_archive` (or `load_archive_at` for a past commit) and the frontend
through `app/lib/archiveStore.ts`, which reads the same index the same way.

A tree with no `archive/` directory is an old checkout: the readers fall back
to the legacy `archive.json`. The writer removes that file and every shard
that no longer holds a row, so a tree never carries two copies.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable

DIRNAME = "archive"
INDEX_NAME = "index.json"
LEGACY_NAME = "archive.json"
UNDATED = "undated"
FORMAT = 1

#: A shard name: a calendar month, or the one shard for undated rows.
SHARD_RE = re.compile(r"^(\d{4}-(0[1-9]|1[0-2])|undated)\.json$")
_DATE_RE = re.compile(r"^(\d{4}-(0[1-9]|1[0-2]))-\d{2}")

REPO = Path(__file__).resolve().parents[2]
BUILD_DIR = REPO / "frontend" / "build-data"
#: The paths in git, for readers of a past commit.
GIT_BUILD = "frontend/build-data"


def shard_dir(build_dir: Path | str | None = None) -> Path:
    return Path(build_dir or BUILD_DIR) / DIRNAME


def legacy_path(build_dir: Path | str | None = None) -> Path:
    return Path(build_dir or BUILD_DIR) / LEGACY_NAME


def shard_name(row: dict) -> str:
    """The shard a row belongs in: its printed_on month, else `undated`."""
    m = _DATE_RE.match(str((row or {}).get("printed_on") or ""))
    return m.group(1) if m else UNDATED


def _dumps(obj) -> str:
    # Exactly export_static.wj: json.dump(obj, fh, ensure_ascii=False),
    # default separators, no trailing newline.
    return json.dumps(obj, ensure_ascii=False)


def archive_present(build_dir: Path | str | None = None) -> bool:
    """True when the tree holds an archive in either layout."""
    return shard_dir(build_dir).is_dir() or legacy_path(build_dir).is_file()


def _assemble(index: dict, read_shard: Callable[[str], str]) -> list:
    if not isinstance(index, dict) or index.get("format") != FORMAT:
        raise ValueError(f"archive index: unknown format {index!r:.80}")
    runs = index.get("runs")
    if not isinstance(runs, list):
        raise ValueError("archive index: no runs")
    shards: dict[str, list] = {}
    taken: dict[str, int] = {}
    out: list = []
    for run in runs:
        name, n = run
        if not SHARD_RE.match(f"{name}.json"):
            raise ValueError(f"archive index: bad shard name {name!r}")
        if name not in shards:
            rows = json.loads(read_shard(f"{name}.json"))
            if not isinstance(rows, list):
                raise ValueError(f"archive shard {name}.json is not an array")
            shards[name] = rows
            taken[name] = 0
        i = taken[name]
        part = shards[name][i:i + n]
        if len(part) != n:
            raise ValueError(f"archive shard {name}.json holds {len(shards[name])} rows, "
                             f"the index reads past it")
        out.extend(part)
        taken[name] = i + n
    for name, rows in shards.items():
        if taken[name] != len(rows):
            raise ValueError(f"archive shard {name}.json holds {len(rows)} rows, "
                             f"the index names {taken[name]}")
    return out


def load_archive(build_dir: Path | str | None = None) -> list:
    """Every archived row, in the order the writer was handed them.

    Reads the shards when `archive/` exists (its index is then required), the
    legacy `archive.json` otherwise. Raises FileNotFoundError when there is
    neither, so a caller decides what a missing archive means."""
    d = shard_dir(build_dir)
    if d.is_dir():
        index = json.loads((d / INDEX_NAME).read_text(encoding="utf-8"))
        return _assemble(index, lambda f: (d / f).read_text(encoding="utf-8"))
    rows = json.loads(legacy_path(build_dir).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError(f"{legacy_path(build_dir)} is not an array")
    return rows


def load_archive_at(commit: str, repo: Path | str | None = None) -> list:
    """The archive as committed at `commit` (either layout), via `git show`."""
    cwd = str(repo or REPO)

    def show(rel: str) -> str:
        return subprocess.check_output(["git", "show", f"{commit}:{rel}"], text=True,
                                       cwd=cwd, stderr=subprocess.DEVNULL)
    base = f"{GIT_BUILD}/{DIRNAME}"
    try:
        index_text = show(f"{base}/{INDEX_NAME}")
    except subprocess.CalledProcessError:
        return json.loads(show(f"{GIT_BUILD}/{LEGACY_NAME}"))
    return _assemble(json.loads(index_text), lambda f: show(f"{base}/{f}"))


def plan_shards(rows: list) -> tuple[dict[str, list], list[list]]:
    """(rows by shard, the index's runs) for `rows`, order kept."""
    shards: dict[str, list] = {}
    runs: list[list] = []
    for r in rows:
        name = shard_name(r)
        shards.setdefault(name, []).append(r)
        if runs and runs[-1][0] == name:
            runs[-1][1] += 1
        else:
            runs.append([name, 1])
    return shards, runs


def _write_if_changed(path: Path, text: str) -> bool:
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except (OSError, UnicodeDecodeError):
        pass
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return True


def write_archive(build_dir: Path | str | None, rows: list) -> dict:
    """Write `rows` as shards plus their index; remove what no longer holds a
    row (a stale shard, the legacy archive.json). A shard whose text is
    unchanged is not rewritten. Returns {shard: row count}."""
    if not isinstance(rows, list):
        raise TypeError("the archive is a list of rows")
    d = shard_dir(build_dir)
    d.mkdir(parents=True, exist_ok=True)
    shards, runs = plan_shards(rows)
    for name, part in shards.items():
        _write_if_changed(d / f"{name}.json", _dumps(part))
    _write_if_changed(d / INDEX_NAME, _dumps({"format": FORMAT, "runs": runs}))
    keep = {f"{n}.json" for n in shards} | {INDEX_NAME}
    for f in d.iterdir():
        if f.is_file() and f.name not in keep and (SHARD_RE.match(f.name)
                                                   or f.name.endswith(".json.tmp")):
            f.unlink()
    legacy = legacy_path(build_dir)
    if legacy.exists():
        legacy.unlink()
    return {n: len(p) for n, p in shards.items()}


def shard_files(build_dir: Path | str | None = None) -> list[Path]:
    """The shard files on disk (not the index), by name."""
    d = shard_dir(build_dir)
    if not d.is_dir():
        return []
    return sorted(f for f in d.iterdir() if f.is_file() and f.name != INDEX_NAME)


def layout_problems(build_dir: Path | str | None = None, max_mb: float = 40.0) -> list[str]:
    """Every breach of the layout, as readable lines (tests/test_feed_buildable.py).

    No shard over `max_mb` (MB = 10^6); no legacy archive.json beside the
    shard directory; the index names exactly the shards on disk; every file
    is a shard name; every row sits in the shard its printed_on names; ids are
    unique across the whole archive."""
    out: list[str] = []
    d = shard_dir(build_dir)
    if not d.is_dir():
        return [f"no shard directory at {d}"]
    if legacy_path(build_dir).exists():
        out.append(f"{LEGACY_NAME} still exists beside {DIRNAME}/")
    try:
        index = json.loads((d / INDEX_NAME).read_text(encoding="utf-8"))
        named = {f"{n}.json" for n, _ in index.get("runs") or []}
    except (OSError, ValueError, TypeError) as e:
        return out + [f"{DIRNAME}/{INDEX_NAME} unreadable: {e}"]
    files = shard_files(build_dir)
    on_disk = {f.name for f in files}
    for f in sorted(on_disk - named):
        out.append(f"{DIRNAME}/{f} is on disk and not in the index")
    for f in sorted(named - on_disk):
        out.append(f"{DIRNAME}/{f} is in the index and not on disk")
    ids: dict = {}
    for f in files:
        mb = f.stat().st_size / 1e6
        if mb > max_mb:
            out.append(f"{DIRNAME}/{f.name}: {mb:.1f} MB, over {max_mb:g} MB")
        if not SHARD_RE.match(f.name):
            out.append(f"{DIRNAME}/{f.name} is not a month (YYYY-MM.json) or {UNDATED}.json")
            continue
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as e:
            out.append(f"{DIRNAME}/{f.name} is not JSON: {e}")
            continue
        want = f.name[:-len(".json")]
        wrong = [r.get("id") for r in rows if shard_name(r) != want]
        if wrong:
            out.append(f"{DIRNAME}/{f.name}: {len(wrong)} row(s) printed outside "
                       f"its month, e.g. {wrong[0]}")
        for r in rows:
            ids[r.get("id")] = ids.get(r.get("id"), 0) + 1
    dup = [i for i, n in ids.items() if n > 1]
    if dup:
        out.append(f"{len(dup)} archive id(s) appear twice, e.g. {dup[0]}")
    if not out:
        try:
            load_archive(build_dir)
        except (OSError, ValueError) as e:
            out.append(f"the index does not read back: {e}")
    return out
