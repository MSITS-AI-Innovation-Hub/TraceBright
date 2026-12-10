// One short message at the foot of the page, read out politely by screen readers.
import { createStore } from "./store";

export interface ToastMessage {
  id: number;
  text: string;
}

export const toastStore = createStore<ToastMessage | null>(null);
let next = 1;

export function toast(text: string): void {
  toastStore.set({ id: next++, text });
}

/** Said to screen readers only: what changed where the reader is not looking. */
export const announceStore = createStore<ToastMessage | null>(null);

export function announce(text: string): void {
  announceStore.set({ id: next++, text });
}
