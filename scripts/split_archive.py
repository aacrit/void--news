#!/usr/bin/env python3
"""Split the legacy build-data/archive.json into monthly shards, once (CEO 2026-12-27).

Reads the one array, writes it through the exporter's own writer
(pipeline/utils/archive_store.py: build-data/archive/YYYY-MM.json plus
index.json), reads the shards back, and only then lets the writer's removal
of archive.json stand: if the read-back differs from the original in any row
or in order, the original is restored and the script fails.

    python3 scripts/split_archive.py              # migrate frontend/build-data
    python3 scripts/split_archive.py --build-dir DIR

Never imports export_static (importing it runs the export).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline.utils import archive_store  # noqa: E402


def canonical_sha(rows: list) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--build-dir", default=str(REPO / "frontend" / "build-data"))
    args = ap.parse_args()
    build = Path(args.build_dir)
    legacy = archive_store.legacy_path(build)
    if archive_store.shard_dir(build).exists():
        print(f"{archive_store.shard_dir(build)} already exists; nothing to split")
        return 0 if not legacy.exists() else 1
    raw = legacy.read_text(encoding="utf-8")
    rows = json.loads(raw)
    before = canonical_sha(rows)
    if json.dumps(rows, ensure_ascii=False) != raw:
        print("WARN  archive.json is not in the exporter's compact format; "
              "the shards will be (the rows are unchanged)")
    backup = legacy.with_name(legacy.name + ".bak")
    shutil.copyfile(legacy, backup)
    try:
        counts = archive_store.write_archive(build, rows)
        back = archive_store.load_archive(build)
        if back != rows or canonical_sha(back) != before:
            raise RuntimeError("the shards do not read back as the original array")
        problems = archive_store.layout_problems(build)
        if problems:
            raise RuntimeError("; ".join(problems))
    except Exception as e:
        shutil.rmtree(archive_store.shard_dir(build), ignore_errors=True)
        shutil.move(backup, legacy)
        print(f"FAIL  {e}; archive.json restored")
        return 1
    backup.unlink()
    print(f"{len(rows)} rows, canonical sha256 {before}")
    for f in archive_store.shard_files(build):
        print(f"  {f.name}: {counts[f.stem]} rows, {f.stat().st_size:,} bytes")
    print(f"archive.json removed; read back identical ({canonical_sha(back)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
