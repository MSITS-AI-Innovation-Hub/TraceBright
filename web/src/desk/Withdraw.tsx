// Withdrawing a procedure's current version: the deliberate way out for a version finalized by mistake. It is archived
// and leaves the board; the version finalized before it, if there is one, is the current version again. Nothing is
// deleted, and Show archived on Drafts brings it back. Offered on Drafts and in a procedure's history.
import { useState, type KeyboardEvent } from "react";
import { useClient } from "../api/context";

export const WITHDRAW = "Withdraw this version";

export function WithdrawConfirm({ runId, name, onDone, onCancel }: { runId: string; name: string; onDone: () => void; onCancel: () => void }) {
  const client = useClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const escape = (e: KeyboardEvent) => {
    if (e.key !== "Escape") return;
    e.preventDefault();
    e.stopPropagation();
    onCancel();
  };
  return (
    <div className="confirm" role="group" aria-label={`Withdraw ${name}`} onKeyDown={escape}>
      <p>Withdraw this version? It is archived and leaves the board. The version finalized before it, if there is one, is current again. Nothing is deleted.</p>
      <div className="confirm-row">
        <button
          type="button"
          className="btn btn-sm btn-danger"
          autoFocus
          aria-busy={busy || undefined}
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError(null);
            try {
              await client.withdrawRun(runId);
              onDone();
            } catch (e) {
              setError((e as Error).message);
              setBusy(false);
            }
          }}
        >
          Withdraw
        </button>
        <button type="button" className="btn btn-sm btn-quiet" onClick={onCancel}>
          Keep it
        </button>
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
