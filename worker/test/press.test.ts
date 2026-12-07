import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, { type Env } from "../src/index";
import { pressTime } from "../src/press";

const NOW = new Date("2026-12-08T08:10:00Z");
const page = (iso: string) => new Response(`<html><time datetime="${iso}">x</time></html>`);
const runs = (n: number) => new Response(JSON.stringify({ total_count: n }));

function mkFetch(opts: { live: string; running?: boolean; dispatch?: number }) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const f = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
    const u = String(url);
    calls.push({ url: u, init });
    if (u.startsWith("https://news.voidvision.org/paper/")) return page(opts.live);
    if (u.includes("/runs?")) return runs(opts.running && u.includes("in_progress") ? 1 : 0);
    if (u.endsWith("/dispatches")) return new Response(null, { status: opts.dispatch ?? 204 });
    return new Response("?", { status: 500 });
  });
  return { f: f as unknown as typeof fetch, calls };
}

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(console, "log").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

describe("press time", () => {
  it("is a no-op with no token (no network, no throw)", async () => {
    const { f, calls } = mkFetch({ live: "2026-12-07T01:00:00Z" });
    expect(await pressTime({}, NOW, f)).toBe("no-token");
    expect(await pressTime({ GH_DISPATCH_TOKEN: "  " }, NOW, f)).toBe("no-token");
    expect(calls).toHaveLength(0);
  });

  it("does not dispatch when today's edition is already live", async () => {
    const { f, calls } = mkFetch({ live: "2026-12-08T03:20:00Z" });
    expect(await pressTime({ GH_DISPATCH_TOKEN: "t" }, NOW, f)).toBe("built");
    expect(calls.some((c) => c.url.endsWith("/dispatches"))).toBe(false);
  });

  it("does not dispatch while a run is in progress", async () => {
    const { f, calls } = mkFetch({ live: "2026-12-07T09:00:00Z", running: true });
    expect(await pressTime({ GH_DISPATCH_TOKEN: "t" }, NOW, f)).toBe("running");
    expect(calls.some((c) => c.url.endsWith("/dispatches"))).toBe(false);
  });

  it("dispatches pipeline.yml on main with the token otherwise", async () => {
    const { f, calls } = mkFetch({ live: "2026-12-07T09:00:00Z" });
    expect(await pressTime({ GH_DISPATCH_TOKEN: "tok" }, NOW, f)).toBe("dispatched");
    const d = calls.find((c) => c.url.endsWith("/dispatches"))!;
    expect(d.url).toBe("https://api.github.com/repos/aacrit/void--news/actions/workflows/pipeline.yml/dispatches");
    expect(d.init?.method).toBe("POST");
    expect(JSON.parse(String(d.init?.body))).toEqual({ ref: "main" });
    expect((d.init?.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });

  it("reports a refused dispatch without throwing", async () => {
    const { f } = mkFetch({ live: "2026-12-07T09:00:00Z", dispatch: 403 });
    expect(await pressTime({ GH_DISPATCH_TOKEN: "t" }, NOW, f)).toBe("error");
  });

  it("the Worker's scheduled handler is a no-op without the secret", async () => {
    const waits: Promise<unknown>[] = [];
    const ctx = { waitUntil: (p: Promise<unknown>) => waits.push(p) } as unknown as ExecutionContext;
    await worker.scheduled({} as ScheduledController, {} as Env, ctx);
    await Promise.all(waits);
    expect(waits).toHaveLength(1);
  });
});
