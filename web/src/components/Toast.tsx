import { useEffect, useState } from "react";
import { announceStore, toastStore } from "../lib/toast";
import { useStore } from "../lib/store";

export function Toast() {
  const message = useStore(toastStore, (m) => m);
  const said = useStore(announceStore, (m) => m);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!message) return;
    setShown(true);
    const timer = setTimeout(() => setShown(false), 2800);
    return () => clearTimeout(timer);
  }, [message]);
  return (
    <>
      <div className={`toast${shown ? " is-on" : ""}`} role="status" aria-live="polite">
        {message?.text}
      </div>
      <div className="visually-hidden" aria-live="polite">
        {said?.text}
      </div>
    </>
  );
}
