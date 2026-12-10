// Settings: the classic report view, remembered on this computer; and, where the deployment allows a choice, whether
// drafts use the models on the agency's AWS account instead of the newer models. Each is one switch with one short
// line, off unless someone turns it on, with no step to confirm.
import { useEffect, useId, useState } from "react";
import { useClient } from "../api/context";
import { loadSettings, setOutside, useOutside } from "../lib/modes";
import { setClassicView, useClassicView } from "../lib/reportView";
import { DemoCheck } from "./Preflight";

function Switch({ title, line, on, busy = false, onChange }: { title: string; line: string; on: boolean; busy?: boolean; onChange: (on: boolean) => void }) {
  const ids = useId();
  return (
    <div className="setting-row">
      <div className="setting-text">
        <h2 id={`${ids}-h`} className="setting-h">
          {title}
        </h2>
        <p id={`${ids}-what`}>{line}</p>
      </div>
      <span className="switch-wrap">
        <button
          type="button"
          role="switch"
          className="switch"
          aria-checked={on}
          aria-labelledby={`${ids}-h`}
          aria-describedby={`${ids}-what`}
          aria-busy={busy || undefined}
          onClick={() => !busy && onChange(!on)}
        >
          <span className="switch-knob" aria-hidden="true" />
        </button>
        <span className="switch-word" aria-hidden="true">
          {on ? "On" : "Off"}
        </span>
      </span>
    </div>
  );
}

export function Settings() {
  const client = useClient();
  const state = useOutside();
  const classic = useClassicView();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    document.title = "Settings · TraceBright";
  }, []);
  // As the server says it now, every time the page is opened.
  useEffect(() => {
    void loadSettings(client);
  }, [client]);

  // The server's `on` is the newer models; the AWS models switch is the other way round.
  async function chooseAws(aws: boolean) {
    setBusy(true);
    setError("");
    try {
      await setOutside(client, !aws);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-sheet settings">
      <header className="page-head">
        <h1>Settings</h1>
        <p className="lede">What staff can change.</p>
      </header>
      <section className="setting" aria-label="Report">
        <Switch title="Classic report view" line="Reports open as before, with the light table. On this computer only." on={classic} onChange={setClassicView} />
      </section>
      {!state.known ? (
        <span className="skel" aria-busy="true" aria-label="Loading the settings" />
      ) : (
        state.allowed && (
          <section className="setting" aria-label="Models">
            <Switch title="AWS models" line="Drafts use the models on the agency's AWS account." on={!state.on} busy={busy} onChange={chooseAws} />
            {error && (
              <p className="field-error" role="alert">
                {error}
              </p>
            )}
          </section>
        )
      )}
      <DemoCheck />
    </div>
  );
}
