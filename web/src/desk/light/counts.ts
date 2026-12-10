import type { Draft, RunStatus } from "../../api/types";

/** The four counts. Quotes checked come from the status when it has counted any, else from the sections
 * already delivered (each carries its final check). */
export function counts(status: RunStatus, draft: Draft | null = null) {
  const sources = status.sources ?? [];
  const read = sources.length ? sources.reduce((n, s) => n + s.read.length, 0) : status.researchers.reduce((n, r) => n + r.sections_read, 0);
  const delivered = draft ? draft.sections.flatMap((s) => s.blocks).flatMap((b) => b.citations) : [];
  const deliveredMissed = delivered.filter((c) => c.check !== "verified").length;
  return {
    read,
    found: status.researchers.reduce((n, r) => n + r.findings, 0),
    checked: status.citations_checked > 0 ? status.citations_checked : delivered.length,
    missed: status.citations_checked > 0 ? Math.max(0, status.citations_checked - status.citations_verified) : deliveredMissed,
  };
}
