import { useState } from "react";
import { useClient } from "../api/context";
import { Icon } from "../components/Icon";
import { toast } from "../lib/toast";

export async function downloadWord(client: ReturnType<typeof useClient>, runId: string, title: string): Promise<void> {
  const { url } = await client.wordLink(runId);
  const link = document.createElement("a");
  link.href = url;
  if (url.startsWith("blob:")) link.download = `${title}.doc`;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export function WordButton({ runId, title, primary, small }: { runId: string; title: string; primary?: boolean; small?: boolean }) {
  const client = useClient();
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    try {
      await downloadWord(client, runId, title);
      toast("Word file downloaded");
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <button type="button" className={`btn${primary ? " btn-primary" : ""}${small ? " btn-sm" : ""}`} onClick={run} aria-busy={busy || undefined}>
      <Icon name="download" />
      {busy ? "Preparing…" : "Download Word"}
    </button>
  );
}
