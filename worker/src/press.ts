/**
 * Press time (WS5, Move 3): the daily edition starts at a fixed hour.
 *
 * GitHub starts pipeline.yml's crons 6-10 h late, so a Cloudflare cron trigger
 * dispatches it at 08:10 UTC, just after the 08:00 UTC Gemini quota reset. The
 * GitHub crons stay as backups: they stand down on today's builtAt.
 *
 * With no GH_DISPATCH_TOKEN secret this logs and does nothing. It also does
 * nothing when today's edition is already live (the Paper page's <time
 * datetime> is feed.builtAt) or a pipeline run is queued or in progress.
 * Any error is logged, never thrown: a missed dispatch is covered by the backups.
 */

export interface PressEnv {
  GH_DISPATCH_TOKEN?: string;
}

export const GH_REPO = "aacrit/void--news";
export const WORKFLOW = "pipeline.yml";
export const LIVE_PAPER_URL = "https://news.voidvision.org/paper/";
const GH = "https://api.github.com";

function ghHeaders(token: string): Record<string, string> {
  return {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "void-api-press-time",
  };
}

/** The UTC date (YYYY-MM-DD) of the edition the live site serves, or null. */
export async function liveBuiltDate(f: typeof fetch): Promise<string | null> {
  const r = await f(`${LIVE_PAPER_URL}?press=${Date.now()}`, {
    headers: { "Cache-Control": "no-cache", "User-Agent": "void-api-press-time" },
  });
  if (!r.ok) return null;
  const html = await r.text();
  const m = /<time[^>]*\bdate[Tt]ime="([^"]+)"/.exec(html);
  if (!m) return null;
  const t = new Date(m[1]);
  return Number.isNaN(t.getTime()) ? null : t.toISOString().slice(0, 10);
}

async function runInProgress(f: typeof fetch, token: string): Promise<boolean> {
  for (const status of ["in_progress", "queued"]) {
    const r = await f(
      `${GH}/repos/${GH_REPO}/actions/workflows/${WORKFLOW}/runs?status=${status}&per_page=1`,
      { headers: ghHeaders(token) },
    );
    if (!r.ok) throw new Error(`run list ${status} answered ${r.status}`);
    const body = (await r.json()) as { total_count?: number };
    if ((body.total_count ?? 0) > 0) return true;
  }
  return false;
}

export type PressResult = "no-token" | "built" | "running" | "dispatched" | "error";

export async function pressTime(
  env: PressEnv,
  now: Date = new Date(),
  f: typeof fetch = fetch,
): Promise<PressResult> {
  const token = (env.GH_DISPATCH_TOKEN ?? "").trim();
  if (!token) {
    console.error("press-time: GH_DISPATCH_TOKEN is not set; nothing dispatched");
    return "no-token";
  }
  try {
    const today = now.toISOString().slice(0, 10);
    const built = await liveBuiltDate(f);
    if (built === today) {
      console.log(`press-time: edition for ${today} already live; not dispatching`);
      return "built";
    }
    if (await runInProgress(f, token)) {
      console.log("press-time: a pipeline run is queued or in progress; not dispatching");
      return "running";
    }
    const r = await f(`${GH}/repos/${GH_REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
      method: "POST",
      headers: { ...ghHeaders(token), "Content-Type": "application/json" },
      body: JSON.stringify({ ref: "main" }),
    });
    if (r.status !== 204) {
      console.error(`press-time: dispatch answered ${r.status}`);
      return "error";
    }
    console.log(`press-time: dispatched ${WORKFLOW} on main for ${today} (live edition: ${built ?? "unreadable"})`);
    return "dispatched";
  } catch (e) {
    console.error("press-time: failed", e instanceof Error ? e.message : String(e));
    return "error";
  }
}
