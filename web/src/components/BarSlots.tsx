// The top bar is the same on every screen; each screen puts its state and actions into it.
import { createContext, useContext, type ReactNode } from "react";
import { createPortal } from "react-dom";

export interface Slots {
  mid: HTMLElement | null;
  act: HTMLElement | null;
}

export const BarContext = createContext<Slots>({ mid: null, act: null });

export function BarMid({ children }: { children: ReactNode }) {
  const { mid } = useContext(BarContext);
  return mid ? createPortal(children, mid) : null;
}

export function BarActions({ children }: { children: ReactNode }) {
  const { act } = useContext(BarContext);
  return act ? createPortal(children, act) : null;
}
