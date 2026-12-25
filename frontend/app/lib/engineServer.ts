import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { EngineStats } from "./engineStats";

/* ---------------------------------------------------------------------------
   engineServer: read frontend/build-data/engine.json at BUILD time.

   Server components only (it reads the file system). /sources and the front
   page both print the measured count of outlets that reported in the latest
   edition beside the roster's size (CEO 2026-12-25), so both read the file
   through this one loader and pass the parsed object down as a prop. Missing
   or unreadable: null, and the copy prints the roster alone rather than a
   guess.
   --------------------------------------------------------------------------- */

export function loadEngine(): EngineStats | null {
  try {
    return JSON.parse(
      readFileSync(join(process.cwd(), "build-data", "engine.json"), "utf-8"),
    ) as EngineStats;
  } catch {
    return null;
  }
}
