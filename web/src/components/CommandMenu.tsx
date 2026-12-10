// Ctrl or Cmd+K: go to a section, open the items, download Word, finalize, start a new draft.
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { OPEN_COMMANDS, type Command } from "../lib/commands";

const Menu = lazy(() => import("./CommandMenuPanel"));

export const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
export const MENU_KEY = isMac ? "⌘K" : "Ctrl K";

export function CommandMenu() {
  const [open, setOpen] = useState(false);
  const back = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const show = () => {
      back.current = document.activeElement as HTMLElement | null;
      setOpen(true);
    };
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (open) setOpen(false);
        else show();
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_COMMANDS, show);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_COMMANDS, show);
    };
  }, [open]);

  if (!open) return null;
  const close = (run?: Command) => {
    setOpen(false);
    const target = back.current;
    if (run) {
      requestAnimationFrame(() => run.run());
    } else if (target?.isConnected) target.focus();
  };
  return (
    <Suspense fallback={null}>
      <Menu onClose={close} />
    </Suspense>
  );
}

