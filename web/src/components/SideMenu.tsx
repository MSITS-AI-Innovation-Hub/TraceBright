// The side menu, on every screen but the access key: the logo, the pages with the current one marked, Recents (the
// newest drafts by title, and View all), and Settings at the foot. A control at its top folds it to a narrow rail of
// icons, each named on hover and on focus. Where it starts, and how it opens when the window is narrow, is in
// lib/menu.
import { useEffect } from "react";
import { USE_SAMPLES } from "../api/client";
import { useClient } from "../api/context";
import { draftName, refreshRecent, useRecent } from "../lib/recent";
import { href, WORKING, type Page, type Route } from "../lib/router";
import { BrandMark, Icon, type IconName } from "./Icon";

const PAGES: { page: Page; label: string; icon: IconName }[] = [
  { page: "home", label: "Home", icon: "home" },
  { page: "procedures", label: "Procedures", icon: "procedures" },
  { page: "drafts", label: "Drafts", icon: "drafts" },
  { page: "library", label: "Source library", icon: "library" },
  { page: "lessons", label: "Lessons", icon: "lessons" },
  { page: "methodology", label: "Methodology", icon: "methodology" },
];

/** How many drafts Recents names. */
export const RECENTS = 5;

interface Props {
  route: Route;
  /** Open, with its words and Recents; otherwise the rail of icons. */
  open: boolean;
  /** Laid over the page (a narrow window), rather than beside it. */
  drawer: boolean;
  onToggle: () => void;
}

export function SideMenu({ route, open, drawer, onToggle }: Props) {
  // In sample mode the menu says so, except where the slim bar of a working screen already does.
  const working = WORKING.has(route.page);
  const client = useClient();
  const recent = useRecent(client);
  const where = route.page === "run" || route.page === "made" || route.page === "replay" ? `${route.page}:${route.runId}` : route.page;
  // Asked again on every change of screen, so a draft just started or just renamed is there.
  useEffect(() => {
    void refreshRecent(client);
  }, [client, where]);

  const current = (page: Page) => route.page === page || (page === "settings" && route.page === "check");
  const runId = "runId" in route ? route.runId : null;
  const link = (page: Page, label: string, icon: IconName) => (
    <a href={href({ page } as Route)} className="side-link" aria-current={current(page) ? "page" : undefined}>
      <Icon name={icon} className="side-icon" />
      <span className="side-label">{label}</span>
    </a>
  );
  const runs = recent.runs?.slice(0, RECENTS) ?? [];

  return (
    <nav className={`side${open ? " is-open" : " is-rail"}${drawer ? " is-drawer" : ""}`} id="side-menu" aria-label="Main">
      <div className="side-top">
        <a className="brand side-brand" href={href({ page: "home" })} aria-label="TraceBright, home">
          <BrandMark />
          <span className="side-word">TraceBright</span>
        </a>
        <button
          type="button"
          className="side-toggle"
          aria-label={open ? "Collapse the menu" : "Open the menu"}
          aria-expanded={open}
          aria-controls="side-menu"
          onClick={onToggle}
        >
          <Icon name="sidebar" />
          <span className="side-label" aria-hidden="true">
            {open ? "Collapse" : "Open the menu"}
          </span>
        </button>
      </div>
      <ul className="side-list">
        {PAGES.map((p) => (
          <li key={p.page}>{link(p.page, p.label, p.icon)}</li>
        ))}
      </ul>
      {open && (
        <div className="side-recents" role="group" aria-labelledby="side-recents-h">
          <p className="side-h" id="side-recents-h">
            Recents
          </p>
          {recent.runs === null && !recent.failed ? (
            <div className="side-skel" aria-hidden="true">
              <span className="skel" />
              <span className="skel skel-short" />
            </div>
          ) : (
            <ul>
              {runs.map((r) => {
                const name = draftName(r);
                return (
                  <li key={r.run_id}>
                    <a className="side-recent" href={href({ page: "run", runId: r.run_id })} title={name} aria-current={runId === r.run_id ? "page" : undefined}>
                      {name}
                    </a>
                  </li>
                );
              })}
              {runs.length > 0 && (
                <li>
                  <a className="side-recent side-all" href={href({ page: "drafts" })}>
                    View all
                  </a>
                </li>
              )}
              {runs.length === 0 && <li className="side-none">{recent.failed ? "Could not be loaded" : "No drafts yet"}</li>}
            </ul>
          )}
        </div>
      )}
      <div className="side-foot">
        {USE_SAMPLES && open && !working && <span className="sample-tag side-sample">Sample data</span>}
        {link("settings", "Settings", "settings")}
      </div>
    </nav>
  );
}
