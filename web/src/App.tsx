import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { getKey, on, USE_SAMPLES } from "./api/client";
import { BarContext, type Slots } from "./components/BarSlots";
import { CommandMenu } from "./components/CommandMenu";
import { ConnectionBar } from "./components/ConnectionBar";
import { SideMenu } from "./components/SideMenu";
import { Toast } from "./components/Toast";
import { AskDesk } from "./desk/AskDesk";
import { useClient } from "./api/context";
import { aheadOf, followLinks, lazyScreen, screens, warmDraftScreens, warmWhenIdle } from "./lib/ahead";
import { useCommands } from "./lib/commands";
import { rememberMenu, useMenuOpen, useNarrow } from "./lib/menu";
import { sharedModels } from "./lib/models";
import { keptSettings, loadSettings, sharedModes } from "./lib/modes";
import { startSession } from "./lib/reads";
import { navigate, parseRoute, useRoute, WORKING } from "./lib/router";
import { sweepDrafts } from "./lib/storage";

// The first paint carries the home page alone. Every other screen is its own file, fetched when the page is idle
// after sign-in and again the moment a link to it is pointed at, so a click never waits for it (lib/ahead).
const RunDesk = lazyScreen(screens.run, (m) => m.RunDesk);
const Library = lazyScreen(screens.library, (m) => m.Library);
const Lessons = lazyScreen(screens.lessons, (m) => m.Lessons);
const ReplayDesk = lazyScreen(screens.replay, (m) => m.ReplayDesk);
const Preflight = lazyScreen(screens.check, (m) => m.Preflight);
const AccessKey = lazy(() => import("./pages/AccessKey").then((m) => ({ default: m.AccessKey })));
const Settings = lazyScreen(screens.settings, (m) => m.Settings);
const Drafts = lazyScreen(screens.drafts, (m) => m.Drafts);
const Methodology = lazyScreen(screens.methodology, (m) => m.Methodology);
const Procedures = lazyScreen(screens.procedures, (m) => m.Procedures);

/** While a draft's screen code arrives (rarely: it is fetched ahead): its frame, still. */
function ReportWaiting() {
  return (
    <main id="main" tabIndex={-1} className="stage-main is-waiting" aria-busy="true" aria-label="Opening the draft">
      <Waiting className="report-waiting" />
    </main>
  );
}

/** While a screen's code arrives (rarely: it is fetched ahead): a quiet page that keeps the frame still. */
function Waiting({ className }: { className: string }) {
  return (
    <div className={className} aria-busy="true" aria-label="Loading">
      <span className="skel skel-title" />
      <span className="skel" />
      <span className="skel" />
      <span className="skel skel-short" />
    </div>
  );
}

const TITLES = {
  home: "Home",
  procedures: "Procedures",
  drafts: "Drafts",
  library: "Source library",
  lessons: "Lessons",
  methodology: "Methodology",
  check: "Check before a demo",
  settings: "Settings",
} as const;

export function App() {
  const route = useRoute();
  const [hasKey, setHasKey] = useState(() => Boolean(getKey()));
  const [rejected, setRejected] = useState(false);
  const [mid, setMid] = useState<HTMLElement | null>(null);
  const [act, setAct] = useState<HTMLElement | null>(null);
  const slots = useMemo<Slots>(() => ({ mid, act }), [mid, act]);

  // The side menu: the rail on the working screens and open elsewhere, unless a person chose otherwise; below 1100 px
  // the rail always, opened as a drawer over the page.
  const working = WORKING.has(route.page);
  const kind = working ? "working" : "pages";
  const kept = useMenuOpen(kind);
  const narrow = useNarrow();
  const [drawer, setDrawer] = useState(false);
  const [sliding, setSliding] = useState(false);
  const open = narrow ? drawer : kept;
  const toggle = () => {
    if (narrow) return setDrawer((d) => !d);
    setSliding(true);
    rememberMenu(kind, !kept);
  };
  // The drawer closes on a change of screen and when the window grows.
  useEffect(() => setDrawer(false), [route, narrow]);
  useEffect(() => {
    if (!sliding) return;
    const t = window.setTimeout(() => setSliding(false), 260);
    return () => window.clearTimeout(t);
  }, [sliding]);
  useEffect(() => {
    if (!drawer) return;
    const keys = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      setDrawer(false);
      document.querySelector<HTMLElement>(".side-toggle")?.focus();
    };
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  }, [drawer]);

  useEffect(() => sweepDrafts(), []);
  // As the page loads: what was kept from last time shows at once; one request brings the first screen and the side
  // menu up to date (and wakes the API, so the first draft starts at once); a draft opened by its address starts
  // loading before its screen's code has arrived; and once the page is idle, every screen's code and the library.
  const client = useClient();
  // Started while the first screen is drawn, before its own effects ask for anything, so they wait for it. Once a
  // session, however often this draws.
  if (hasKey) {
    keptSettings(client);
    void startSession(client);
    warmDraftScreens();
  }
  useEffect(() => {
    if (!hasKey) return;
    const route = parseRoute(window.location.hash);
    if (route.page !== "home") aheadOf(client, route);
    void startSession(client).then(() => {
      sharedModels(client).catch(() => {});
      sharedModes(client).catch(() => {});
      void loadSettings(client, { whenStale: true });
    });
    warmWhenIdle(client);
  }, [client, hasKey]);
  // A link pointed at, focused or touched starts loading what it opens.
  useEffect(() => (hasKey ? followLinks(client) : undefined), [client, hasKey]);
  useEffect(
    () =>
      on("keyRejected", () => {
        setRejected(true);
        setHasKey(false);
      }),
    [],
  );
  useEffect(() => {
    if (!working) document.title = `${TITLES[route.page as keyof typeof TITLES]} · TraceBright`;
  }, [route, working]);

  useCommands("pages", () => [
    { group: "Go to", label: "Home", run: () => navigate({ page: "home" }) },
    { group: "Go to", label: "Procedures", run: () => navigate({ page: "procedures" }) },
    { group: "Go to", label: "Drafts", run: () => navigate({ page: "drafts" }) },
    { group: "Go to", label: "Source library", run: () => navigate({ page: "library" }) },
    { group: "Go to", label: "Lessons", run: () => navigate({ page: "lessons" }) },
    { group: "Go to", label: "Methodology", run: () => navigate({ page: "methodology" }) },
    { group: "Go to", label: "Check before a demo", run: () => navigate({ page: "check" }) },
    { group: "Go to", label: "Settings", run: () => navigate({ page: "settings" }) },
    { group: "Go to", label: open ? "Collapse the menu" : "Open the menu", run: toggle },
  ]);

  if (!hasKey) {
    return (
      <Suspense fallback={<main className="key-page" id="main" aria-busy="true" />}>
        <AccessKey
          rejected={rejected}
          onAccepted={() => {
            setRejected(false);
            setHasKey(true);
          }}
        />
      </Suspense>
    );
  }

  const current = route.page;
  const plain = current === "drafts" || current === "methodology" || current === "procedures";
  const sheet = current === "library" || current === "lessons" || current === "check" || current === "settings";

  return (
    <BarContext.Provider value={slots}>
      <div className={`app page-${current}${!narrow && open ? " is-menu-open" : " is-menu-rail"}${sliding ? " is-sliding" : ""}`}>
        {/* The address is the page's own (#/...), so the link moves the focus itself rather than change it. */}
        <a
          className="skip-link"
          href="#main"
          onClick={(e) => {
            e.preventDefault();
            const main = document.getElementById("main");
            main?.focus({ preventScroll: true });
            main?.scrollIntoView({ block: "start" });
          }}
        >
          Skip to the document
        </a>
        <SideMenu route={route} open={open} drawer={narrow} onToggle={toggle} />
        {narrow && drawer && <div className="side-scrim" aria-hidden="true" onClick={() => setDrawer(false)} />}
        <div className="shell-main">
          {/* The working screens keep a slim bar for the draft's state and actions; other pages have none. */}
          {working && (
            <header className="bar">
              <div className="bar-mid" ref={setMid} />
              <div className="bar-act" ref={setAct} />
              {USE_SAMPLES && <span className="sample-tag">Sample data</span>}
            </header>
          )}
          <ConnectionBar />
          {current === "home" && <AskDesk />}
          {(route.page === "run" || route.page === "made") && (
            <Suspense fallback={<ReportWaiting />}>
              <RunDesk key={route.runId} runId={route.runId} finished={route.page === "made"} />
            </Suspense>
          )}
          {route.page === "replay" && (
            <Suspense fallback={<ReportWaiting />}>
              <ReplayDesk key={route.runId} runId={route.runId} />
            </Suspense>
          )}
          {plain && (
            <main id="main" tabIndex={-1} className="page-plain">
              <Suspense fallback={<Waiting className="page-waiting" />}>{current === "drafts" ? <Drafts /> : current === "procedures" ? <Procedures /> : <Methodology />}</Suspense>
            </main>
          )}
          {sheet && (
            <main id="main" tabIndex={-1} className="page-wrap">
              <Suspense fallback={<div className="page-sheet is-loading" aria-busy="true" />}>
                {route.page === "library" ? (
                  <Library source={route.source ?? null} section={route.section ?? null} />
                ) : route.page === "lessons" ? (
                  <Lessons />
                ) : route.page === "settings" ? (
                  <Settings />
                ) : (
                  <Preflight />
                )}
              </Suspense>
            </main>
          )}
        </div>
        <CommandMenu />
        <Toast />
      </div>
    </BarContext.Provider>
  );
}
