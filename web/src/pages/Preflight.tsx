// A quiet check before a demo: is every model answering, is the runtime reachable, is the library loaded. It runs
// from Settings; the /check address shows it on a page of its own. The last answer shows at once with when it was
// made (the server keeps it a few minutes), and every check runs again behind it unless it is under half a minute old.
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { Client } from "../api/client";
import { useClient } from "../api/context";
import type { Preflight as Answer, PreflightCheck } from "../api/types";
import { Icon, type IconName } from "../components/Icon";
import { cacheOf } from "../lib/cache";

const LOOK: Record<PreflightCheck["state"], [IconName, string]> = {
  ok: ["check", "Ok"],
  warning: ["notice", "Warning"],
  failed: ["fail", "Failed"],
};

/** An answer this recent is not checked again on opening. */
export const RECHECK_AFTER_MS = 30_000;
const KEY = "preflight";

/** "Checked just now", "Checked 4 min ago", or the time for an older answer. */
export function checkedWhen(iso: string | undefined, now = Date.now()): string {
  if (!iso) return "";
  const at = Date.parse(iso);
  if (!Number.isFinite(at)) return "";
  const minutes = Math.floor((now - at) / 60_000);
  if (minutes < 1) return "Checked just now";
  if (minutes < 60) return `Checked ${minutes} min ago`;
  return `Checked at ${new Date(at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).toLowerCase()}`;
}

interface CheckState {
  answer: Answer | null;
  /** Every check is running now. */
  checking: boolean;
  error: string | null;
}

/** The check: the last answer at once, then, when it is not recent, every check again; `again` runs them now. */
function useCheck(client: Client, auto: boolean) {
  const cache = cacheOf(client);
  const [state, setState] = useState<CheckState>(() => ({ answer: cache.value<Answer>(KEY) ?? null, checking: false, error: null }));
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  const show = useCallback(
    (answer: Answer) => {
      cache.put(KEY, answer);
      if (live.current) setState((s) => ({ ...s, answer, error: null }));
    },
    [cache],
  );
  const fresh = useCallback(async () => {
    setState((s) => ({ ...s, checking: true, error: null }));
    try {
      show(await client.getPreflight({ fresh: true }));
    } catch (e) {
      if (live.current) setState((s) => ({ ...s, error: (e as Error).message }));
    } finally {
      if (live.current) setState((s) => ({ ...s, checking: false }));
    }
  }, [client, show]);
  const open = useCallback(async () => {
    let last = cache.value<Answer>(KEY) ?? null;
    if (!last) {
      setState((s) => ({ ...s, checking: true }));
      try {
        // The last answer when the server has a recent one; else every check now.
        last = await client.getPreflight();
        show(last);
      } catch (e) {
        if (live.current) setState((s) => ({ ...s, checking: false, error: (e as Error).message }));
        return;
      }
    }
    const age = last.checked ? Date.now() - Date.parse(last.checked) : 0;
    if (age > RECHECK_AFTER_MS) await fresh();
    else if (live.current) setState((s) => ({ ...s, checking: false }));
  }, [cache, client, fresh, show]);
  useEffect(() => {
    if (auto) void open();
  }, [auto, open]);
  return { ...state, open, again: fresh };
}

export function summary(answer: Answer): string {
  const failed = answer.checks.find((c) => c.state === "failed");
  if (!answer.ready || failed) return failed ? `Not ready. ${failed.name}: ${failed.text}` : "Not ready.";
  const warnings = answer.checks.filter((c) => c.state === "warning").length;
  return warnings ? `Ready for a demo, with ${warnings === 1 ? "1 thing" : `${warnings} things`} to note below.` : "Ready for a demo.";
}

/** Each check with its shape and word, and the runs used today. */
function Checks({ answer }: { answer: Answer }) {
  return (
    <>
      <ul className="checks">
        {answer.checks.map((c) => {
          const [icon, word] = LOOK[c.state];
          return (
            <li key={c.name} className={`check is-${c.state}`}>
              <span className="check-s">
                <Icon name={icon} />
                {word}
              </span>
              <span className="check-n">{c.name}</span>
              <span className="check-t">{c.text}</span>
            </li>
          );
        })}
      </ul>
      <p className="check-runs num">
        {answer.runs_today} of {answer.runs_limit} runs used today.
      </p>
    </>
  );
}

const Waiting = () => (
  <ul className="checks" aria-busy="true" aria-label="Checking">
    {[0, 1, 2, 3, 4, 5].map((i) => (
      <li key={i}>
        <span className="skel" />
      </li>
    ))}
  </ul>
);

export function Preflight() {
  const client = useClient();
  const check = useCheck(client, true);
  useEffect(() => {
    document.title = "Check before a demo · TraceBright";
  }, []);
  const { answer, checking, error } = check;
  const when = answer ? checkedWhen(answer.checked) : "";

  return (
    <div className="page-sheet preflight">
      <header className="page-head">
        <h1>Check before a demo</h1>
        <p className="lede" role="status" aria-live="polite">
          {error && !answer ? `The check could not be run. ${error}` : answer ? summary(answer) : "Checking…"}
        </p>
        <p className="check-when num">{answer ? [when, checking ? "Checking again…" : error ? `It could not be checked again. ${error}` : ""].filter(Boolean).join(" · ") : ""}</p>
      </header>
      {!answer && checking ? <Waiting /> : answer ? <Checks answer={answer} /> : null}
      <p>
        <button type="button" className="btn" onClick={() => void check.again()} aria-busy={checking || undefined} disabled={checking}>
          {checking ? "Checking…" : "Check again"}
        </button>
      </p>
    </div>
  );
}

/** The check as a row of Settings: nothing is asked until staff run it; then the last answer shows at once. */
export function DemoCheck() {
  const client = useClient();
  const check = useCheck(client, false);
  const [ran, setRan] = useState(false);
  const ids = useId();
  const { answer, checking, error } = check;
  const shown = ran ? answer : null;

  return (
    <section className="setting setting-check" aria-labelledby={`${ids}-h`}>
      <div className="setting-row">
        <div className="setting-text">
          <h2 id={`${ids}-h`} className="setting-h">
            Check before a demo
          </h2>
          <p>Models, runtime, search, library, today's drafts, the last run.</p>
        </div>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => {
            if (checking) return;
            if (ran) void check.again();
            else void check.open();
            setRan(true);
          }}
          aria-busy={checking || undefined}
        >
          {checking ? "Checking…" : ran ? "Check again" : "Run check"}
        </button>
      </div>
      <p className="check-sum" role="status" aria-live="polite">
        {!ran ? "" : error && !shown ? `The check could not be run. ${error}` : shown ? summary(shown) : ""}
      </p>
      {shown && <p className="check-when num">{[checkedWhen(shown.checked), checking ? "Checking again…" : ""].filter(Boolean).join(" · ")}</p>}
      {ran && checking && !shown ? <Waiting /> : shown ? <Checks answer={shown} /> : null}
    </section>
  );
}
