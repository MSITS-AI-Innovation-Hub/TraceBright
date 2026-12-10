// Time to content: from a click to the frame where the screen's own content is drawn, measured in the page itself
// (each animation frame), and whether any frame in between showed an empty screen beside the menu.
import type { Locator, Page } from "@playwright/test";

export interface Timed {
  /** Milliseconds from the click to the first frame with the content. */
  ms: number;
  /** A frame in between had nothing beside the menu: no screen, or a screen with no words and no placeholder. */
  empty: boolean;
}

/** What each screen counts as its content: never a placeholder. */
export const CONTENT = {
  home: ".home-card",
  procedures: ".procs .prow",
  drafts: ".dp-table .dp-row, .drafts-page .dp-empty",
  report: "main[aria-label='The report'] [id^='block-'], .sheet [id^='block-']",
  reportSource: ".qb-page .qb-src-text:not(.is-loading), .lt-source .src-text",
  library: ".lb-table .lb-row",
  librarySource: ".lb-panel .lb-secs li",
  librarySection: ".lb-read .lb-read-text p",
  lessons: ".lesson-list .lesson:not(.is-placeholder), .page-sheet .empty-state",
  methodology: ".m-figs b",
  settings: ".settings .setting-row",
} as const;

/** Click (after a short hover, as a person's pointer rests before clicking, unless `hover` is 0) and time how long
 * until `content` is drawn. */
export async function clickAndTime(page: Page, target: Locator, content: string, { hover = 0, timeout = 20_000 } = {}): Promise<Timed> {
  await target.scrollIntoViewIfNeeded();
  if (hover > 0) {
    await target.hover();
    await page.waitForTimeout(hover);
  }
  await page.evaluate((selector) => {
    const w = window as unknown as { __tb?: { t0: number | null; done: number | null; empty: boolean } };
    const state = { t0: null as number | null, done: null as number | null, empty: false };
    w.__tb = state;
    const shown = (el: Element) => {
      const box = el.getBoundingClientRect();
      return box.width > 0 && box.height > 0 && getComputedStyle(el).visibility !== "hidden";
    };
    const emptyFrame = () => {
      const main = document.getElementById("main");
      if (!main) return true;
      if (main.querySelector(".skel, [aria-busy='true']")) return false;
      return (main.textContent ?? "").trim() === "";
    };
    const look = () => {
      const el = Array.from(document.querySelectorAll(selector)).find(shown);
      if (el) {
        state.done = performance.now();
        return;
      }
      if (emptyFrame()) state.empty = true;
      requestAnimationFrame(look);
    };
    document.addEventListener(
      "click",
      () => {
        state.t0 = performance.now();
        look();
      },
      { capture: true, once: true },
    );
  }, content);
  await target.click();
  await page.waitForFunction(() => (window as unknown as { __tb: { done: number | null } }).__tb.done !== null, null, { timeout, polling: 16 });
  return page.evaluate(() => {
    const s = (window as unknown as { __tb: { t0: number; done: number; empty: boolean } }).__tb;
    return { ms: Math.round(s.done - s.t0), empty: s.empty };
  });
}

/** Reload the page and time from the start of the load until `content` is drawn. */
export async function reloadAndTime(page: Page, content: string, timeout = 20_000): Promise<number> {
  await page.reload({ waitUntil: "commit" });
  await page.waitForFunction(
    (selector) => {
      const el = Array.from(document.querySelectorAll(selector)).find((e) => {
        const box = e.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
      });
      if (el) (window as unknown as { __seenAt: number }).__seenAt = performance.now();
      return Boolean(el);
    },
    content,
    { timeout, polling: "raf" },
  );
  return Math.round(await page.evaluate(() => (window as unknown as { __seenAt: number }).__seenAt));
}
