// Hash addresses, so the page works from any static host without server rewrites.
import { useEffect, useState } from "react";

export type Route =
  | { page: "home" }
  | { page: "run"; runId: string }
  | { page: "replay"; runId: string }
  | { page: "made"; runId: string }
  | { page: "procedures" }
  | { page: "drafts" }
  | { page: "library"; source?: string; section?: string }
  | { page: "lessons" }
  | { page: "methodology" }
  | { page: "check" }
  | { page: "settings" };

export type Page = Route["page"];

/** The screens where a draft is worked on: the run screen, a replay and the report. They need the width, so the side
 * menu starts as a rail there, and they keep a slim bar for the draft's state and actions. */
export const WORKING: ReadonlySet<Page> = new Set<Page>(["run", "replay", "made"]);

const part = (s: string) => {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
};

export function parseRoute(hash: string): Route {
  const path = hash.replace(/^#/, "");
  const run = path.match(/^\/runs\/([^/]+)$/);
  if (run) return { page: "run", runId: part(run[1]) };
  const replay = path.match(/^\/runs\/([^/]+)\/replay$/);
  if (replay) return { page: "replay", runId: part(replay[1]) };
  const made = path.match(/^\/runs\/([^/]+)\/made$/);
  if (made) return { page: "made", runId: part(made[1]) };
  const library = path.match(/^\/library(?:\/([^/]+)(?:\/([^/]+))?)?$/);
  if (library) {
    const [, source, section] = library;
    return source ? (section ? { page: "library", source: part(source), section: part(section) } : { page: "library", source: part(source) }) : { page: "library" };
  }
  if (path === "/procedures") return { page: "procedures" };
  if (path === "/drafts") return { page: "drafts" };
  if (path === "/lessons") return { page: "lessons" };
  if (path === "/methodology") return { page: "methodology" };
  if (path === "/check") return { page: "check" };
  if (path === "/settings") return { page: "settings" };
  return { page: "home" };
}

export function href(route: Route): string {
  switch (route.page) {
    case "run":
      return `#/runs/${encodeURIComponent(route.runId)}`;
    case "replay":
      return `#/runs/${encodeURIComponent(route.runId)}/replay`;
    case "made":
      return `#/runs/${encodeURIComponent(route.runId)}/made`;
    case "procedures":
      return "#/procedures";
    case "drafts":
      return "#/drafts";
    case "library":
      if (!route.source) return "#/library";
      return `#/library/${encodeURIComponent(route.source)}${route.section ? `/${encodeURIComponent(route.section)}` : ""}`;
    case "lessons":
      return "#/lessons";
    case "methodology":
      return "#/methodology";
    case "check":
      return "#/check";
    case "settings":
      return "#/settings";
    default:
      return "#/";
  }
}

export function navigate(route: Route): void {
  window.location.hash = href(route);
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash));
  useEffect(() => {
    const update = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}
