// The one place that says what made a draft, in a few words: its mode and the models used
// ("Expert · Models: Sonnet 5.5, Haiku 5.5"). Every screen that names them asks here. Where the models ran is
// never said.
import { modelLabel } from "../api/messages";
import type { Draft, RunStatus } from "../api/types";
import { modeName } from "./modes";

type Who = Pick<Draft, "model" | "models" | "mode" | "model_names"> | null;
type Run = Pick<RunStatus, "model" | "models" | "mode" | "model_names" | "usage"> | null;

const ROLE_ORDER = ["lead", "researcher", "writer"];

/** "Sonnet 5.5" from "Claude Sonnet 5.5". */
const short = (id: string) => modelLabel(id).replace(/^Claude\s+/i, "");

/** The models used, as short names in display order: as the server gives them, else from the models the draft
 * and its run name, each once. */
export function modelNames(draft: Who, status: Run): string[] {
  const given = draft?.model_names?.length ? draft.model_names : status?.model_names?.length ? status.model_names : null;
  if (given) return [...new Set(given.filter(Boolean))];
  const rank = (role: string) => ROLE_ORDER.indexOf(role) + 1 || 9;
  const byRole = Object.entries(status?.usage?.by_role ?? {})
    .sort(([a], [b]) => rank(a) - rank(b))
    .flatMap(([, row]) => Object.keys(row?.models ?? {}));
  const ids = [
    ...(draft?.models?.length ? draft.models : (status?.models ?? [])),
    draft?.model ?? status?.model ?? null,
    ...byRole,
  ].filter((id): id is string => Boolean(id));
  return [...new Set(ids.map(short))];
}

/** "Models: Sonnet 5.5, Haiku 5.5", or "Model: Haiku 5.5"; empty when none is known. */
export function modelsWords(names: string[]): string {
  if (!names.length) return "";
  return `${names.length === 1 ? "Model" : "Models"}: ${names.join(", ")}`;
}

/** The mode a draft was made in, by its name today ("Expert"); null for a draft with none. */
export function madeMode(draft: Who, status: Run): string | null {
  return modeName(draft?.mode ?? status?.mode ?? status?.usage?.mode ?? null);
}

/** "Expert · Models: Sonnet 5.5, Haiku 5.5": the mode, when the draft has one, and the models. */
export function madeLabel(draft: Who, status: Run): string {
  return [madeMode(draft, status), modelsWords(modelNames(draft, status))].filter(Boolean).join(" · ");
}
