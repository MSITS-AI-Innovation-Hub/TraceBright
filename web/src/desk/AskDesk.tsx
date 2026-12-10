// The home page: the question with the mark before it, the request box in the middle of the space above the recent
// drafts, and under it the three newest drafts as cards. The agency's procedures are on their own page; every draft
// made is on the Drafts page; how a draft is made is on the Methodology page.
import { useEffect } from "react";
import { shortDate } from "../api/messages";
import { useClient } from "../api/context";
import type { RunSummary } from "../api/types";
import { useCommands } from "../lib/commands";
import { draftName, refreshRecent, useRecent } from "../lib/recent";
import { href, navigate } from "../lib/router";
import { Composer } from "./Composer";
import { DraftTag, standingOf } from "./DraftTag";
import { useStart } from "./useStart";

/** How many drafts the home page shows. */
export const HOME_CARDS = 3;

/** "Nov 28" this year, "Nov 28, 2025" before it. */
export function cardDate(iso: string, now = new Date()): string {
  const day = shortDate(iso);
  return new Date(iso).getFullYear() === now.getFullYear() ? day.replace(/, \d{4}$/, "") : day;
}

/** A small abstract page: a title, a few lines, and for a draft code has checked, one stretch lit where quotes were
 * found word for word. The lengths come from the draft's id, so each card looks a little different and never changes. */
function Preview({ run }: { run: RunSummary }) {
  let h = 0;
  for (const c of run.run_id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  const w = (i: number, low: number, span: number) => low + ((h >>> (i * 3)) % span);
  const lit = run.state === "ready" || run.state === "finalized";
  const litRow = h % 3;
  return (
    <span className="hc-pv" aria-hidden="true">
      <span className="hc-sheet">
        <i className="hc-title" style={{ width: `${w(0, 38, 22)}%` }} />
        {[0, 1, 2].map((i) => (
          <i key={i} className="hc-line" style={{ width: `${w(i + 1, 62, 32)}%` }}>
            {lit && i === litRow && <b style={{ left: `${w(i + 4, 8, 30)}%`, width: `${w(i + 5, 22, 16)}%` }} />}
          </i>
        ))}
      </span>
    </span>
  );
}

function RecentCards({ runs }: { runs: RunSummary[] }) {
  return (
    <section className="home-recent" aria-labelledby="home-recent-h">
      <div className="home-recent-head">
        <h2 id="home-recent-h">Recent drafts</h2>
        <a href={href({ page: "drafts" })}>View all</a>
      </div>
      <ul className="home-cards">
        {runs.map((r) => {
          const name = draftName(r);
          const when = cardDate(r.started);
          return (
            <li key={r.run_id}>
              <a className="home-card" href={href({ page: "run", runId: r.run_id })}>
                <Preview run={r} />
                <span className="hc-t" title={name}>
                  {name}
                </span>
                <span className="hc-m">
                  <DraftTag standing={standingOf(r.state)} open={r.open_flags} />
                  <span className="hc-d num">{when}</span>
                </span>
              </a>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function AskDesk() {
  const client = useClient();
  const recent = useRecent(client);
  const s = useStart();
  useEffect(() => {
    void refreshRecent(client);
  }, [client]);
  const runs = recent.runs?.slice(0, HOME_CARDS) ?? [];
  const latest = recent.runs?.find((r) => r.state === "ready" || r.state === "finalized");

  useCommands("home", () => (latest ? [{ group: "Go to", label: "Open the latest draft", run: () => navigate({ page: "run", runId: latest.run_id }) }] : []));

  return (
    <main id="main" tabIndex={-1} className={`home${recent.runs === null && !recent.failed ? " is-waiting" : ""}`}>
      <div className="home-ask">
        <Composer
          models={s.models.data}
          modes={s.modes.data?.modes ?? null}
          modesFailed={Boolean(s.modes.error)}
          mode={s.mode}
          onMode={s.chooseMode}
          busy={s.busy}
          error={s.error}
          onSubmit={s.start}
        />
      </div>
      {runs.length > 0 ? (
        <RecentCards runs={runs} />
      ) : recent.runs === null && !recent.failed ? (
        <div className="home-recent is-placeholder" aria-hidden="true" />
      ) : null}
    </main>
  );
}
