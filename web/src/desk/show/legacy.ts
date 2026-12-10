/** `?legacy=1` on the page address keeps the earlier stage (desk/stage) for a live run and a replay, in place of
 * the run screen. In sample mode the same switch also opens the finished sample draft as a run saved before the
 * live contract (api/samples). */
export function legacyStage(): boolean {
  return typeof window !== "undefined" && new URLSearchParams(window.location.search).get("legacy") === "1";
}
