import { useState, type FormEvent } from "react";
import { KeyRejected, setKey, USE_SAMPLES, Unreachable } from "../api/client";
import { useClient } from "../api/context";
import { BrandMark } from "../components/Icon";
import { rememberModelLabels } from "../api/messages";
import type { ModelChoice } from "../api/types";
import { cacheOf } from "../lib/cache";
import { keys, signIn } from "../lib/reads";

export function AccessKey({ onAccepted, rejected }: { onAccepted: () => void; rejected?: boolean }) {
  const client = useClient();
  const [value, setValue] = useState("");
  const [message, setMessage] = useState(rejected ? "That key was not accepted." : "");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!value.trim()) {
      setMessage("Enter the key first.");
      return;
    }
    setBusy(true);
    setKey(value.trim());
    try {
      // The key is checked by the request that brings the first screen.
      await signIn(client);
      rememberModelLabels(cacheOf(client).value<ModelChoice[]>(keys.models) ?? []);
      onAccepted();
    } catch (e) {
      if (e instanceof KeyRejected) setMessage("That key was not accepted.");
      else if (e instanceof Unreachable) setMessage("Cannot reach TraceBright. Check your connection and try again.");
      else setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="key-page" id="main">
      <form className="key-card" onSubmit={submit} noValidate>
        <p className="brand brand-large">
          <BrandMark />
          TraceBright
        </p>
        <h1 className="key-title">Welcome</h1>
        <p className="muted">TraceBright drafts MDRS procedures. Every quote is checked word for word against its source.</p>
        <label htmlFor="access-key" className="field-label">
          Enter the access key your team gave you.
        </label>
        <input
          id="access-key"
          className="input"
          type="password"
          autoComplete="off"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
            if (message && !rejected) setMessage("");
          }}
          aria-invalid={message ? true : undefined}
          aria-describedby={message ? "key-message" : undefined}
          autoFocus
        />
        {message && (
          <p id="key-message" className="field-error" role="alert">
            {message}
          </p>
        )}
        {USE_SAMPLES && <p className="hint">Sample mode: the key is “sample”.</p>}
        <button type="submit" className="btn btn-primary btn-block" aria-busy={busy || undefined}>
          {busy ? "Checking…" : "Continue"}
        </button>
      </form>
    </main>
  );
}
