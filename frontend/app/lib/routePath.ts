"use client";

import { usePathname } from "next/navigation";
import { BASE_PATH } from "./utils";

/* The route the chrome (masthead, tab bar, drawer, player, On Air panel)
   reads its section from: the pathname with BASE_PATH stripped.

   One exception, the not-found document. Pages serves out/404.html for every
   unknown path, and that file was prerendered at /_not-found, so its masthead
   carries no section. On the client usePathname() returns the URL the reader
   typed, so /story/<unknown>/, /history/<unknown>/ and /weekly/<unknown>/
   rendered a Deep Dive, History or Weekly masthead over the server's plain
   one and React threw #418 on every load (UX audit 2026-12-24, N4; /nope-page/
   was clean because it maps to no section either way).

   The 404 page marks its <main> with data-void-not-found. The first time the
   hook runs in a browser, during hydration and before any client navigation,
   it records the path that document was served at; on that path the hook
   answers /_not-found, as the server did, so the tree hydrates as it was
   rendered. Any other path is read as it is. verify-headless
   `not-found-hydrates` asserts the three section paths load with no page
   error. */
export const NOT_FOUND_ROUTE = "/_not-found";

let notFoundAt: string | null | undefined;

function strip(pathname: string | null | undefined): string {
  return (pathname || "/").replace(BASE_PATH, "") || "/";
}

/** The path the not-found document was served at, read once from the DOM the
 *  server sent (so before any client navigation); null on every other page. */
function servedNotFoundAt(): string | null {
  if (notFoundAt === undefined) {
    notFoundAt = document.querySelector("[data-void-not-found]")
      ? strip(window.location.pathname)
      : null;
  }
  return notFoundAt;
}

export function useRoutePath(): string {
  const route = strip(usePathname());
  if (typeof document === "undefined") return route;
  const at = servedNotFoundAt();
  return at !== null && route === at ? NOT_FOUND_ROUTE : route;
}
