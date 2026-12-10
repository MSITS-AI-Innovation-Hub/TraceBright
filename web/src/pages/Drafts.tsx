// Every draft made, by procedure: the agency's procedures in the board's order, then own requests, newest first
// inside each, with a search. Each row gives the title or request, where it stands, when it was started, the mode and
// Open; the row in focus also offers Archive, or on a procedure's current version, Withdraw this version with a short
// confirmation. Archived drafts are hidden until "Show archived" is on, then shown quietly with Unarchive. Nothing is
// deleted.
import { Fragment, useEffect, useRef, useState } from "react";
import { useClient } from "../api/context";
import type { RunSummary } from "../api/types";
import { Icon } from "../components/Icon";
import { DraftTag, standingOf } from "../desk/DraftTag";
import { WITHDRAW, WithdrawConfirm } from "../desk/Withdraw";
import { byProcedure, matches, modeOfRun, startedWhen, versionName } from "../lib/drafts";
import { useCached } from "../lib/cache";
import { useModeNames, useModes } from "../lib/modes";
import { afterArchive, keys } from "../lib/reads";
import { href } from "../lib/router";
import { toast } from "../lib/toast";

const FINISHED = new Set(["ready", "finalized", "failed"]);

export function Drafts() {
  const client = useClient();
  const [showArchived, setShowArchived] = useState(false);
  // The drafts and the board as last seen, at once; asked again on every visit.
  const runs = useCached(client, keys.runs(showArchived), () => client.listRuns({ archived: showArchived }));
  const procedures = useCached(client, keys.procedures, () => client.getProcedures());
  useModes(client);
  useModeNames();
  const [query, setQuery] = useState("");
  // The row in focus (by keyboard) and the row under the pointer: only they offer Archive.
  const [focused, setFocused] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [archived, setArchived] = useState<Record<string, boolean>>({});
  // The current version being withdrawn: its confirmation shows under its row.
  const [withdrawing, setWithdrawing] = useState<string | null>(null);
  const focusNext = useRef<string | null>(null);
  useEffect(() => {
    document.title = "Drafts · TraceBright";
  }, []);

  const current = new Set(
    (procedures.data?.divisions ?? [])
      .flatMap((d) => d.procedures)
      .map((p) => p.current?.run_id)
      .filter(Boolean),
  );
  const all: RunSummary[] = (runs.data ?? []).map((run) => ({ ...run, archived: archived[run.run_id] ?? Boolean(run.archived) }));
  const listed = showArchived ? all : all.filter((r) => !r.archived);
  const groups = byProcedure(listed, procedures.data).map((g) => ({
    ...g,
    rows: g.rows.filter((r) => !query.trim() || matches([r.title ?? r.request, g.name, g.division, modeOfRun(r)], query)),
  }));
  const shown = groups.filter((g) => g.rows.length);
  const found = shown.reduce((n, g) => n + g.rows.length, 0);
  const live = listed.filter((r) => !r.archived).length;
  const kept = listed.length - live;
  const count = !runs.data
    ? ""
    : query.trim()
      ? `${found} of ${listed.length}`
      : `${live} ${live === 1 ? "draft" : "drafts"}${showArchived ? ` · ${kept} archived` : ""}`;

  useEffect(() => {
    if (!focusNext.current) return;
    document.getElementById(`dp-open-${focusNext.current}`)?.focus();
    focusNext.current = null;
  });

  /** Where focus goes when a row leaves the list: the next row, else the one before. */
  const nextAfter = (runId: string) => {
    const order = shown.flatMap((g) => g.rows.map((r) => r.run_id));
    const at = order.indexOf(runId);
    return order[at + 1] ?? order[at - 1] ?? null;
  };

  async function setKept(run: RunSummary, title: string, value: boolean) {
    setBusy(run.run_id);
    setProblem(null);
    // Where focus goes when the row leaves the list: the next row, else the one before.
    const order = shown.flatMap((g) => g.rows.map((r) => r.run_id));
    const at = order.indexOf(run.run_id);
    try {
      await client.archiveRun(run.run_id, value);
      afterArchive(client, run.run_id, value);
      if (value && !showArchived) focusNext.current = order[at + 1] ?? order[at - 1] ?? null;
      setArchived((all) => ({ ...all, [run.run_id]: value }));
      toast(value ? `Archived ${title}.` : `${title} is back in the list.`);
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="drafts-page">
      <header className="dp-head">
        <h1>Drafts</h1>
        <span className="dp-count num" aria-live="polite">
          {count}
        </span>
        <div className="dp-end">
          <label className="dp-arch">
            <button type="button" role="switch" className="switch switch-sm" aria-checked={showArchived} onClick={() => setShowArchived((on) => !on)}>
              <span className="switch-knob" aria-hidden="true" />
            </button>
            Show archived
          </label>
          <label className="dp-search">
            <Icon name="find" />
            <input type="search" placeholder="Search drafts" aria-label="Search drafts" value={query} onChange={(e) => setQuery(e.target.value)} />
          </label>
          <a className="btn btn-primary" href={href({ page: "home" })}>
            New draft
          </a>
        </div>
      </header>
      {problem && (
        <p className="dp-problem" role="alert">
          <Icon name="fail" />
          {problem}
        </p>
      )}
      {runs.loading && !runs.data ? (
        <div className="dp-loading" aria-busy="true" aria-label="Loading the drafts">
          {[0, 1, 2, 3].map((i) => (
            <span key={i} className="skel" />
          ))}
        </div>
      ) : runs.error && !runs.data ? (
        <p className="dp-empty">
          The drafts could not be loaded. {runs.error.message}{" "}
          <button type="button" className="link-btn" onClick={runs.reload}>
            Try again
          </button>
        </p>
      ) : listed.length === 0 ? (
        <p className="dp-empty">No drafts yet.</p>
      ) : found === 0 ? (
        <p className="dp-empty">No draft matches “{query.trim()}”.</p>
      ) : (
        <table className="dp-table">
          <caption className="visually-hidden">Every draft by procedure, newest first</caption>
          <colgroup>
            <col />
            <col className="dp-c-mode" />
            <col className="dp-c-status" />
            <col className="dp-c-when" />
            <col className="dp-c-act" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Draft</th>
              <th scope="col">Mode</th>
              <th scope="col">Status</th>
              <th scope="col" className="dp-when">
                Started
              </th>
              <th scope="col">
                <span className="visually-hidden">Actions</span>
              </th>
            </tr>
          </thead>
          {shown.map((g) => (
            <tbody key={g.key || "own"} className="dp-group">
              <tr>
                <th scope="colgroup" colSpan={5} className="dp-group-h">
                  {g.name}
                  {g.division && <span className="dp-group-d">{g.division}</span>}
                </th>
              </tr>
              {g.rows.map((r) => {
                const title = r.title ?? r.request;
                const when = startedWhen(r.started);
                const mode = modeOfRun(r);
                const isCurrent = current.has(r.run_id);
                const canArchive = !r.archived && FINISHED.has(r.state) && !isCurrent;
                const canWithdraw = !r.archived && isCurrent && r.state === "finalized";
                const active = focused === r.run_id || hovered === r.run_id;
                const named = `${title}, ${versionName({ ...r, finalized: r.state === "finalized" ? r.updated : null })}`;
                return (
                  <Fragment key={r.run_id}>
                    <tr
                      className={`dp-row${r.archived ? " is-archived" : ""}`}
                      onFocus={() => setFocused(r.run_id)}
                      onBlur={(e) => {
                        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFocused((f) => (f === r.run_id ? null : f));
                      }}
                      onPointerEnter={() => setHovered(r.run_id)}
                      onPointerLeave={() => setHovered((h) => (h === r.run_id ? null : h))}
                    >
                      <td className="dp-t">
                        <b title={title}>{title}</b>
                        {(isCurrent || r.archived) && <span>{r.archived ? "Archived" : "Current version"}</span>}
                      </td>
                      <td className="dp-m">
                        {mode || (
                          <>
                            <span aria-hidden="true">–</span>
                            <span className="visually-hidden">Not recorded</span>
                          </>
                        )}
                      </td>
                      <td>
                        <DraftTag standing={standingOf(r.state)} open={r.open_flags} finalizedOn={r.state === "finalized" ? r.updated : null} />
                      </td>
                      <td className="dp-when num">{when}</td>
                      <td className="dp-a">
                        <a id={`dp-open-${r.run_id}`} className="btn btn-sm" href={href({ page: "run", runId: r.run_id })} aria-label={`Open ${title}, ${when}`}>
                          Open
                        </a>
                        {active && (canArchive || r.archived) && (
                          <button
                            type="button"
                            className="btn btn-sm dp-keep"
                            aria-label={`${r.archived ? "Unarchive" : "Archive"} ${named}`}
                            aria-busy={busy === r.run_id || undefined}
                            disabled={busy !== null}
                            onClick={() => void setKept(r, title, !r.archived)}
                          >
                            {r.archived ? "Unarchive" : "Archive"}
                          </button>
                        )}
                        {(active || withdrawing === r.run_id) && canWithdraw && (
                          <button
                            type="button"
                            className="btn btn-sm dp-keep"
                            aria-label={`${WITHDRAW}: ${named}`}
                            aria-expanded={withdrawing === r.run_id}
                            disabled={busy !== null}
                            onClick={() => setWithdrawing((w) => (w === r.run_id ? null : r.run_id))}
                          >
                            {WITHDRAW}
                          </button>
                        )}
                      </td>
                    </tr>
                    {withdrawing === r.run_id && (
                      <tr className="dp-confirm">
                        <td colSpan={5}>
                          <WithdrawConfirm
                            runId={r.run_id}
                            name={named}
                            onCancel={() => {
                              setWithdrawing(null);
                              document.getElementById(`dp-open-${r.run_id}`)?.focus();
                            }}
                            onDone={() => {
                              if (!showArchived) focusNext.current = nextAfter(r.run_id);
                              setWithdrawing(null);
                              setArchived((all) => ({ ...all, [r.run_id]: true }));
                              afterArchive(client, r.run_id, true);
                              toast(`Withdrew ${title}. It is archived; nothing was deleted.`);
                            }}
                          />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          ))}
        </table>
      )}
    </div>
  );
}
