// The agency's procedures, reached from the side menu: the board by division, each with where it stands, Open, Draft or
// Draft new version, a newer draft under its current version, and its History. At the top, the mode the one-click
// Draft uses: the same remembered choice as the request box on the home page.
import { useEffect } from "react";
import { useClient } from "../api/context";
import { Board } from "../desk/Board";
import { ModeMenu } from "../desk/Composer";
import { useStart } from "../desk/useStart";
import { Icon } from "../components/Icon";
import { useCached } from "../lib/cache";
import { keys } from "../lib/reads";

export function Procedures() {
  const client = useClient();
  // The board as last seen, at once; asked again on every visit.
  const procedures = useCached(client, keys.procedures, () => client.getProcedures());
  const s = useStart();
  useEffect(() => {
    document.title = "Procedures · TraceBright";
  }, []);
  const modes = s.modes.data?.modes ?? null;

  const tools =
    modes === null ? (
      s.modes.error ? null : (
        <span className="skel skel-inline procs-mode-skel" aria-hidden="true" />
      )
    ) : modes.length > 1 ? (
      <ModeMenu modes={modes} mode={s.mode} onMode={s.chooseMode} named className="btn btn-sm procs-mode" />
    ) : null;

  return (
    <div className="procs-page">
      {s.error && (
        <p className="dp-problem" role="alert">
          <Icon name="fail" />
          {s.error}
        </p>
      )}
      {procedures.error && !procedures.data ? (
        <>
          <h1 className="procs-h1">MDRS procedures</h1>
          <p className="dp-empty">
            The procedures could not be loaded. {procedures.error.message}{" "}
            <button type="button" className="link-btn" onClick={procedures.reload}>
              Try again
            </button>
          </p>
        </>
      ) : !procedures.loading && (procedures.data?.divisions.length ?? 0) === 0 ? (
        <>
          <h1 className="procs-h1">MDRS procedures</h1>
          <p className="dp-empty">No procedures are listed on this server. Type a request on the home page instead.</p>
        </>
      ) : (
        <Board data={procedures.data} loading={procedures.loading} busy={s.busyProcedure} onStart={s.startProcedure} tools={tools} onChanged={procedures.reload} />
      )}
    </div>
  );
}
