import { useSyncExternalStore } from "react";

/** Whether a media query matches now, kept up to date. False where the browser cannot tell (tests). */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (change) => {
      const list = window.matchMedia?.(query);
      list?.addEventListener("change", change);
      return () => list?.removeEventListener("change", change);
    },
    () => Boolean(window.matchMedia?.(query).matches),
    () => false,
  );
}

/** The rail is hidden at this width and below (desk.css). */
export const NARROW = "(max-width: 1100px)";
