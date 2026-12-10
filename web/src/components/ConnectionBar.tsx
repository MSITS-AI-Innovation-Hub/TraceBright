import { useEffect, useState } from "react";
import { on } from "../api/client";
import { Icon } from "./Icon";

export function ConnectionBar() {
  const [down, setDown] = useState(false);
  useEffect(() => on("connection", (ok) => setDown(!ok)), []);
  if (!down) return null;
  return (
    <div className="connection-bar" role="alert">
      <Icon name="warning" />
      Cannot reach TraceBright. Your edits are kept in this browser and will be saved when the connection returns.
    </div>
  );
}
