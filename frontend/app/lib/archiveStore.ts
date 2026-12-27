/* ---------------------------------------------------------------------------
   archiveStore — the one reader of the printed archive on disk.

   The archive is monthly shards (CEO 2026-12-27): one file had reached 57 MB
   and GitHub refuses any file over 100 MB, which would refuse the pipeline's
   whole data commit. The writer is pipeline/utils/archive_store.py:

     build-data/archive/index.json    {"format": 1, "runs": [[shard, n], ...]}
     build-data/archive/2026-12.json  a compact JSON array per month
     build-data/archive/undated.json  a row whose printed_on is not a date

   `runs` is the order: take n rows from that shard, then the next run, so the
   rows come back exactly as the writer was handed them. A tree with no
   `archive/` directory is an old checkout and falls back to the legacy
   `archive.json`. Pure fs + path, no React, so the Node tests compile and
   read through it too (test/labels.test.mjs, test/summary-paragraphs).
   --------------------------------------------------------------------------- */

import { existsSync, readFileSync } from "fs";
import { join } from "path";

export const ARCHIVE_DIRNAME = "archive";
export const ARCHIVE_INDEX = "index.json";
export const ARCHIVE_LEGACY = "archive.json";
const FORMAT = 1;
const SHARD_RE = /^(\d{4}-(0[1-9]|1[0-2])|undated)$/;

/** True when `buildDir` holds an archive in either layout. */
export function archivePresent(buildDir: string): boolean {
  return existsSync(join(buildDir, ARCHIVE_DIRNAME)) || existsSync(join(buildDir, ARCHIVE_LEGACY));
}

/**
 * Every archived row, in the writer's order. Throws when there is no archive
 * or it does not read back whole (a shard short of its index, or longer);
 * the caller decides what a missing archive means.
 */
export function readArchiveRows<T = unknown>(buildDir: string): T[] {
  const dir = join(buildDir, ARCHIVE_DIRNAME);
  if (!existsSync(dir)) {
    const rows = JSON.parse(readFileSync(join(buildDir, ARCHIVE_LEGACY), "utf-8"));
    if (!Array.isArray(rows)) throw new Error(`${ARCHIVE_LEGACY} is not an array`);
    return rows as T[];
  }
  const index = JSON.parse(readFileSync(join(dir, ARCHIVE_INDEX), "utf-8"));
  if (!index || index.format !== FORMAT || !Array.isArray(index.runs)) {
    throw new Error(`archive index: unknown format`);
  }
  const shards = new Map<string, T[]>();
  const taken = new Map<string, number>();
  const out: T[] = [];
  for (const [name, n] of index.runs as [string, number][]) {
    if (!SHARD_RE.test(name)) throw new Error(`archive index: bad shard name ${name}`);
    if (!shards.has(name)) {
      const rows = JSON.parse(readFileSync(join(dir, `${name}.json`), "utf-8"));
      if (!Array.isArray(rows)) throw new Error(`archive shard ${name}.json is not an array`);
      shards.set(name, rows as T[]);
      taken.set(name, 0);
    }
    const rows = shards.get(name)!;
    const i = taken.get(name)!;
    if (i + n > rows.length) {
      throw new Error(`archive shard ${name}.json holds ${rows.length} rows, the index reads past it`);
    }
    for (let k = i; k < i + n; k++) out.push(rows[k]);
    taken.set(name, i + n);
  }
  for (const [name, rows] of shards) {
    if (taken.get(name) !== rows.length) {
      throw new Error(`archive shard ${name}.json holds ${rows.length} rows, the index names ${taken.get(name)}`);
    }
  }
  return out;
}
