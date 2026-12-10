// Starting a draft, from the request box on the home page or a procedure's one-click Draft on the Procedures page: the
// mode chosen (the last one chosen on this computer, else the server's default, shared by both pages), the models,
// and what happens while the run is asked for.
import { useEffect, useState } from "react";
import { useClient } from "../api/context";
import type { ModeId, Procedure, StartRunInput } from "../api/types";
import { rememberStarted } from "../hooks/useLiveRun";
import { rememberModelLabels } from "../api/messages";
import { screens } from "../lib/ahead";
import { useCached } from "../lib/cache";
import { noteFlight } from "../lib/flight";
import { rememberMode, startingMode, useModes } from "../lib/modes";
import { afterStart, keys, startedRow } from "../lib/reads";
import { navigate } from "../lib/router";

export function useStart() {
  const client = useClient();
  // Both shown at once from what the page keeps, and asked again when out of date.
  const models = useCached(client, keys.models, () => client.getModels());
  useEffect(() => {
    if (models.data) rememberModelLabels(models.data);
  }, [models.data]);
  const modes = useModes(client);
  const [picked, setPicked] = useState<ModeId | null>(null);
  const mode = picked ?? (modes.data ? (startingMode(modes.data.modes)?.id ?? null) : null);
  const chooseMode = (id: ModeId) => {
    rememberMode(id);
    setPicked(id);
  };
  const [busy, setBusy] = useState(false);
  const [busyProcedure, setBusyProcedure] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function start(input: StartRunInput, model: string | null) {
    setBusy(true);
    setError(null);
    try {
      // The run screen's code comes while the run is asked for, so the screen draws the moment it is opened.
      const [{ run_id }] = await Promise.all([client.startRun(input), screens.run().catch(() => null)]);
      afterStart(client, startedRow(run_id, input));
      // Until the run answers, it is shown with the mode and the models that mode uses now.
      const setup = input.model ? null : modes.data?.modes.find((m) => m.id === input.mode)?.setup;
      rememberStarted(
        run_id,
        input.request,
        input.model ?? model,
        setup ? { mode: input.mode ?? null, models: [...new Set([setup.lead, setup.researcher, setup.writer])] } : undefined,
      );
      noteFlight(document.querySelector<HTMLTextAreaElement>(".ask-box .ask-req"), input.request);
      navigate({ page: "run", runId: run_id });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
      setBusyProcedure(null);
    }
  }

  const fallback = models.data?.find((m) => m.default)?.model_id ?? null;
  /** A procedure's one click drafts in the mode chosen. */
  const startProcedure = (p: Procedure) => {
    setBusyProcedure(p.procedure_id);
    const setup = modes.data?.modes.find((m) => m.id === mode)?.setup;
    void start({ request: p.request, procedure_id: p.procedure_id, mode }, setup?.writer ?? fallback);
  };

  return { models, modes, mode, chooseMode, busy, busyProcedure, error, start, startProcedure };
}
