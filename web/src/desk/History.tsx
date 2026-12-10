// A procedure's history, opened from its row on the board: every draft made for it, newest first, each named by what
// it is and its date ("Finalized Nov 20, 2026", "Draft Nov 24, 2026"), where it stands, its mode, and Open. The current
// version also offers Withdraw this version, with a short confirmation.
import { useState, type KeyboardEvent } from "react";
import { useClient } from "../api/context";
import type { HistoryDraft, Procedure } from "../api/types";
import { modeOfRun, versionName } from "../lib/drafts";
import { useModeNames } from "../lib/modes";
import { useCached } from "../lib/cache";
import { afterArchive, keys } from "../lib/reads";
import { href } from "../lib/router";
import { DraftTag, standingOf, type Standing } from "./DraftTag";
import { toast } from "../lib/toast";
import { WITHDRAW, WithdrawConfirm } from "./Withdraw";

/** Where a draft in the history stands: the current version, archived, or its state. An earlier finalized version
 * says so in its name, and needs no tag. */
function standingIn(d: HistoryDraft): Standing | null {
  if (d.current) return "current";
  if (d.archived) return "archived";
  if (d.state === "finalized") return null;
  return standingOf(d.state);
}

export function History({ id, procedure, onClose, onChanged }: { id: string; procedure: Procedure; onClose: () => void; onChanged?: () => void }) {
  const client = useClient();
  const history = useCached(client, keys.history(procedure.procedure_id), () => client.getHistory(procedure.procedure_id));
  const [withdrawing, setWithdrawing] = useState<string | null>(null);
  useModeNames();
  const escape = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    e.preventDefault();
    e.stopPropagation();
    onClose();
  };
  const drafts = history.data?.drafts ?? [];
  return (
    <div className="ph" id={id} role="region" aria-label={`History of ${procedure.name}`} onKeyDown={escape}>
      {history.loading && !history.data ? (
        <div className="ph-loading" aria-busy="true" aria-label="Loading the history">
          <span className="skel" />
          <span className="skel" />
        </div>
      ) : history.error && !history.data ? (
        <p className="ph-note" role="alert">
          The history could not be loaded. {history.error.message}{" "}
          <button type="button" className="link-btn" onClick={history.reload}>
            Try again
          </button>
        </p>
      ) : drafts.length === 0 ? (
        <p className="ph-note">No drafts yet.</p>
      ) : (
        <ul className="ph-list">
          {drafts.map((d) => {
            const name = versionName(d);
            const s = standingIn(d);
            const mode = modeOfRun(d);
            const asking = withdrawing === d.run_id;
            return (
              <li key={d.run_id} className={`ph-item${d.archived ? " is-archived" : ""}`}>
                <div className={`ph-row${d.archived ? " is-archived" : ""}`}>
                  <span className="ph-v num">
                    <span className="ph-vn">{name}</span>
                    {d.current && d.state === "finalized" && !d.archived && (
                      <button
                        type="button"
                        className="btn btn-sm ph-withdraw"
                        aria-label={`${WITHDRAW}: ${procedure.name}, ${name}`}
                        aria-expanded={asking}
                        onClick={() => setWithdrawing(asking ? null : d.run_id)}
                      >
                        {WITHDRAW}
                      </button>
                    )}
                  </span>
                  <span className="ph-s">{s && <DraftTag standing={s} open={d.open_flags} />}</span>
                  <span className="ph-a">
                    <span className="ph-m">{mode}</span>
                    <a className="btn btn-sm" href={href({ page: "run", runId: d.run_id })} aria-label={`Open ${name}${d.current ? ", the current version" : ""}`}>
                      Open
                    </a>
                  </span>
                </div>
                {asking && (
                  <div className="ph-confirm">
                    <WithdrawConfirm
                      runId={d.run_id}
                      name={`${procedure.name}, ${name}`}
                      onCancel={() => setWithdrawing(null)}
                      onDone={() => {
                        setWithdrawing(null);
                        toast(`Withdrew ${procedure.name}, ${name}. It is archived; nothing was deleted.`);
                        afterArchive(client, d.run_id, true);
                        history.reload();
                        onChanged?.();
                      }}
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
