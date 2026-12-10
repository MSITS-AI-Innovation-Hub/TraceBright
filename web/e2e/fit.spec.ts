// Nothing cut, overlapping or scrolling sideways at a projector's 1280 by 720 and a laptop's 1366 by 768; the run
// screen with no scrolling at all, usable at 150% zoom, and nothing on it moving while a run plays.
import { expect, test, type Page } from "@playwright/test";
import { block, chooseDocument, freshStart, goProcedures, lightTable, openSampleDraft, overQuotes, part, reportSummary, startRun } from "./helpers";

test.use({ reducedMotion: "reduce" });

/** What opens over the quotes column lies within the window and over the column, its buttons in view. */
async function pageFits(page: Page, name: string) {
  const out = await page.evaluate(() => {
    const el = document.querySelector<HTMLElement>(".qb-page")!;
    const r = el.getBoundingClientRect();
    const bad: string[] = [];
    if (r.right > window.innerWidth + 1 || r.bottom > window.innerHeight + 1) bad.push(`page ${Math.round(r.right)}x${Math.round(r.bottom)}`);
    for (const b of el.querySelectorAll<HTMLElement>("button")) {
      const x = b.getBoundingClientRect();
      if (x.width && (x.right > r.right + 1 || x.left < r.left - 1)) bad.push(`button ${b.textContent} outside`);
    }
    return bad;
  });
  expect(out, `${name} does not fit`).toEqual([]);
}

/** Every scroll area, and the page, fits its width. */
async function fitsWidth(page: Page, name: string) {
  const wide = await page.evaluate(() =>
    Array.from(document.querySelectorAll<HTMLElement>("html, body, .side, .shell-main, .frame, .rail, .sheet-wrap, .light, .page-wrap, .page-sheet, .src-text, .item-body, .bar, .run-show, .qb, .qb-stage, .qb-page, .qb-src-text, .qb-rail-list, .home, .home-cards, .procs-page, .drafts-page, .method, .library, .lb-panel, .lb-col, .lb-read-body"))
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== "visible" ? true : el.tagName === "HTML" && el.scrollWidth > el.clientWidth + 1)
      .map((el) => `${el.tagName.toLowerCase()}.${el.className}`),
  );
  expect(wide, `${name} scrolls sideways`).toEqual([]);
}

/** The run screen fits the window: no page scroll, every part in view, the researchers' rows in their space, the
 * sections' rows on their page, and the card's buttons inside the card; the three boxes share one top and one bottom,
 * and the clock and the stages under them keep their edges. */
async function showFits(page: Page, name: string) {
  const out = await page.evaluate(() => {
    const bad: string[] = [];
    if (document.documentElement.scrollHeight > window.innerHeight + 1) bad.push(`page ${document.documentElement.scrollHeight} > ${window.innerHeight}`);
    for (const el of document.querySelectorAll<HTMLElement>("[data-pin]")) {
      const r = el.getBoundingClientRect();
      if (r.bottom > window.innerHeight + 1 || r.right > window.innerWidth + 1 || r.left < -1 || r.top < -1) bad.push(`${el.dataset.pin} at ${Math.round(r.left)},${Math.round(r.top)}-${Math.round(r.right)},${Math.round(r.bottom)}`);
    }
    const inside = (selector: string, within: string) => {
      for (const el of document.querySelectorAll<HTMLElement>(selector)) {
        const box = el.closest(within)!.getBoundingClientRect();
        const r = el.getBoundingClientRect();
        if (r.bottom > box.bottom + 1 || r.right > box.right + 1) bad.push(`${selector} ${Math.round(r.top)}-${Math.round(r.bottom)} outside ${within}`);
      }
    };
    inside(".rs-row", ".rs-rows");
    inside(".rs-sec", ".rs-page");
    inside(".rs-btns", ".rs-card");
    inside(".rs-facts", ".rs-card");
    inside(".rs-in", ".rs-col");
    const at = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
    const [left, mid, right] = ["left", "mid", "right"].map((pin) => at(`[data-pin="${pin}"]`));
    const spread = (values: number[]) => Math.max(...values) - Math.min(...values);
    if (spread([left.top, mid.top, right.top]) > 1 || spread([left.bottom, mid.bottom, right.bottom]) > 1) bad.push(`the boxes are uneven: tops ${[left.top, mid.top, right.top].map(Math.round)}, bottoms ${[left.bottom, mid.bottom, right.bottom].map(Math.round)}`);
    if (Math.abs(mid.left - left.right - (right.left - mid.right)) > 1) bad.push("the gaps between the boxes differ");
    const clock = at(".rs-clock");
    const track = at(".rs-track");
    if (Math.abs(clock.left - left.left) > 1 || Math.abs(track.left - mid.left) > 1 || Math.abs(track.right - right.right) > 1) bad.push("the clock and the stages are not under the boxes");
    // A row's name and counts stay on their line.
    for (const el of document.querySelectorAll<HTMLElement>(".rs-r1, .rs-tally .rs-sub, .rs-hd")) {
      if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflow !== "visible") bad.push(`${el.className} is cut`);
    }
    return bad;
  });
  expect(out, `${name} does not fit the window`).toEqual([]);
}

/** A row's words stay on their line: a procedure's or a draft's tag and button are never pushed over or cut. */
async function ownLines(page: Page, name: string) {
  const out = await page.evaluate(() => {
    const bad: string[] = [];
    for (const row of document.querySelectorAll<HTMLElement>(".prow-line, .ph-row, .dp-row, .lb-row, .hc-m, .procs-head")) {
      const r = row.getBoundingClientRect();
      for (const el of row.querySelectorAll<HTMLElement>(".tag, .btn")) {
        const e = el.getBoundingClientRect();
        if (e.right > r.right + 1 || e.left < r.left - 1 || el.scrollWidth > el.clientWidth + 1) bad.push(`${el.textContent} in ${row.textContent?.slice(0, 40)}`);
      }
    }
    return bad;
  });
  expect(out, `${name}: a tag or button does not fit its row`).toEqual([]);
}

/** A menu opened from the request box sits inside the window. */
async function inView(page: Page, menu: ReturnType<Page["getByRole"]>, name: string) {
  const box = (await menu.boundingBox())!;
  const size = page.viewportSize()!;
  expect(box.x + box.width, `${name} runs off the right`).toBeLessThanOrEqual(size.width);
  expect(box.y + box.height, `${name} runs off the bottom`).toBeLessThanOrEqual(size.height);
}

/** The Library's rows keep one grid: every standing tag starts, and every Open button ends, in the same place; the
 * figures stay on one line. */
async function libraryAligned(page: Page) {
  const out = await page.evaluate(() => {
    const at = (selector: string, side: "left" | "right") =>
      new Set(Array.from(document.querySelectorAll<HTMLElement>(selector)).map((el) => Math.round(el.getBoundingClientRect()[side]))).size;
    return { tags: at(".lb-row .lb-st", "left"), buttons: at(".lb-row .lb-act .btn", "right"), band: Math.round(document.querySelector(".lb-facts")!.getBoundingClientRect().height), lines: Array.from(document.querySelectorAll<HTMLElement>(".lb-line")).map((el) => Math.round(el.getBoundingClientRect().height)) };
  });
  expect(out.tags, "the standing tags are not in one column").toBe(1);
  expect(out.buttons, "the Open buttons are not in one column").toBe(1);
  expect(out.band, "the figures take more room than two totals and two lines").toBeLessThan(150);
  for (const line of out.lines) expect(line, "a line of the breakdown wraps").toBeLessThan(26);
}

/** The Methodology figures are drawn at full size and every label sits inside its figure. */
async function figuresHold(page: Page) {
  const out = await page.evaluate(() => {
    const bad: string[] = [];
    for (const svg of document.querySelectorAll<SVGSVGElement>(".m-fig svg")) {
      const f = svg.getBoundingClientRect();
      if (f.width < 900) bad.push(`a figure is drawn at ${Math.round(f.width)} px`);
      for (const t of svg.querySelectorAll("text")) {
        const r = t.getBoundingClientRect();
        if (r.right > f.right + 1 || r.left < f.left - 1) bad.push(`"${t.textContent}" leaves its figure`);
      }
    }
    return bad;
  });
  expect(out, "the figures do not hold").toEqual([]);
}

for (const size of [
  { width: 1280, height: 720 },
  { width: 1366, height: 768 },
]) {
  test.describe(`at ${size.width} by ${size.height}`, () => {
    test.use({ viewport: size });

    test("the Library fits at its real size: the figures on one line, rows on one grid, a menu, a source open", async ({ page }) => {
      await freshStart(page, { search: "?case=library" });
      await page.getByRole("link", { name: "Source library", exact: true }).click();
      await page.getByRole("group", { name: "The library in figures" }).waitFor();
      await fitsWidth(page, "library");
      await ownLines(page, "library");
      await libraryAligned(page);
      await page.getByRole("button", { name: /^Standing: / }).click();
      await inView(page, page.getByRole("menu", { name: "Standing" }), "the standing menu");
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: /^Open Mississippi Code of 1972 Annotated, Title 25, Chapter 65/ }).click();
      const panel = page.getByRole("region", { name: "Miss. Code Ann., Title 25, Chapter 65" });
      await inView(page, panel, "a source open");
      await expect(panel.getByRole("button", { name: "Close" })).toBeInViewport();
      await panel.getByRole("listitem").first().waitFor();
      await fitsWidth(page, "library, a source open");
      // A long source, searched, and a section open beside its list.
      await page.goto("/?case=library#/library/fr-2024-08363");
      const long = page.locator(".lb-panel");
      await expect(long.getByRole("listitem")).toHaveCount(344);
      await page.locator(".lb-panel").getByRole("searchbox").fill("12");
      await page.locator(".lb-panel .lb-sec").first().click();
      await page.locator(".lb-read").waitFor();
      await inView(page, long, "a section open beside the sections");
      await fitsWidth(page, "library, a section open");
      await page.keyboard.press("Escape");
      await page.keyboard.press("Escape");
      await expect(long).toBeHidden();
      await page.getByRole("searchbox", { name: "Find a source" }).fill("Title 32");
      await fitsWidth(page, "library, filtered");
      await libraryAligned(page);
    });

    test("adding a document: the dialog in view with a long name, the document open, its row on the grid", async ({ page }) => {
      await freshStart(page, { search: "?case=library" });
      await page.getByRole("link", { name: "Source library", exact: true }).click();
      await page.getByRole("group", { name: "The library in figures" }).waitFor();
      await page.getByRole("button", { name: "Add document" }).click();
      const dialog = page.getByRole("dialog", { name: "Add document" });
      const name = `${"district-monitoring-review-".repeat(4)}guide.txt`;
      await chooseDocument(page, name);
      await inView(page, dialog, "the add document dialog");
      const inside = await dialog.evaluate((box) => {
        const r = box.getBoundingClientRect();
        const out = Array.from(box.querySelectorAll<HTMLElement>("button, input:not([type=file]), .lb-file-d")).filter((el) => {
          const e = el.getBoundingClientRect();
          return e.right > r.right + 1 || e.left < r.left - 1;
        });
        return { out: out.map((el) => el.textContent), wide: box.scrollWidth > box.clientWidth + 1 };
      });
      expect(inside, "the dialog's parts leave it").toEqual({ out: [], wide: false });
      await fitsWidth(page, "library, the add document dialog");
      await dialog.getByRole("button", { name: "Add", exact: true }).click();
      const panel = page.getByRole("region", { name: /^District monitoring review/ });
      await panel.getByRole("listitem").first().waitFor();
      await inView(page, panel, "a document staff added, open");
      await expect(panel.getByRole("button", { name: "Remove" })).toBeInViewport();
      await fitsWidth(page, "library, a document staff added, open");
      await page.keyboard.press("Escape");
      await expect(panel).toBeHidden();
      await page.getByRole("searchbox", { name: "Find a source" }).fill("review");
      await expect(page.getByRole("button", { name: /^Open District monitoring review/ })).toHaveCount(1);
      await fitsWidth(page, "library, a document staff added, listed");
      await ownLines(page, "library, a document staff added, listed");
      await libraryAligned(page);
    });

    test("every screen fits", async ({ page }) => {
      await page.clock.install();
      await freshStart(page, { key: false });
      await page.getByLabel("Enter the access key your team gave you.").waitFor();
      await fitsWidth(page, "access key");
      await freshStart(page);
      await page.getByRole("region", { name: "Recent drafts" }).getByRole("listitem").first().waitFor();
      await fitsWidth(page, "home");
      await ownLines(page, "home");
      await page.getByRole("button", { name: /^Mode: / }).click();
      await inView(page, page.getByRole("menu", { name: "Mode" }), "the mode menu");
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "Add notes or an older draft" }).click();
      await inView(page, page.getByRole("menu", { name: "Add" }), "the add menu");
      await page.keyboard.press("Escape");
      // The menu folded, and the home page still fits.
      await page.getByRole("button", { name: "Collapse the menu" }).click();
      await fitsWidth(page, "home, the menu a rail");
      await page.getByRole("button", { name: "Open the menu" }).click();
      await goProcedures(page);
      await fitsWidth(page, "procedures");
      await ownLines(page, "procedures");
      await page.getByRole("button", { name: /^Mode: / }).click();
      await inView(page, page.getByRole("menu", { name: "Mode" }), "the procedures' mode menu");
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "History of Annual risk assessment" }).click();
      await page.getByRole("region", { name: "History of Annual risk assessment" }).getByRole("listitem").first().waitFor();
      await fitsWidth(page, "procedures, a history open");
      await ownLines(page, "procedures, a history open");
      await page.getByRole("link", { name: "Drafts", exact: true }).click();
      await page.getByRole("table").waitFor();
      await fitsWidth(page, "drafts");
      await ownLines(page, "drafts");
      await page.getByRole("switch", { name: "Show archived" }).click();
      await page.getByText("Test Procedure").waitFor();
      await page.getByRole("link", { name: /^Open Test Procedure/ }).focus();
      await page.getByRole("button", { name: /^Unarchive / }).waitFor();
      await fitsWidth(page, "drafts, archived shown");
      await ownLines(page, "drafts, archived shown");
      await page.getByRole("link", { name: /^Open Annual Internal Audit Risk Assessment, Nov 18/ }).focus();
      await page.getByRole("button", { name: /^Withdraw this version/ }).waitFor();
      await ownLines(page, "drafts, a current version in focus");
      await page.getByRole("link", { name: "Methodology", exact: true }).click();
      await page.getByText("sections, stored word for word").waitFor();
      await fitsWidth(page, "methodology");
      await figuresHold(page);
      await page.getByRole("link", { name: "TraceBright, home" }).click();
      await startRun(page);
      await page.clock.runFor(2000);
      await showFits(page, "the run screen, searching");
      await page.clock.runFor(20_000);
      await page.getByText("8 researchers", { exact: true }).waitFor();
      await fitsWidth(page, "the run screen, reading");
      await showFits(page, "the run screen, reading");
      await expect(page.locator(".rs-rows")).toHaveClass(/is-full/);
      await page.clock.runFor(40_000);
      await fitsWidth(page, "the run screen, writing");
      await showFits(page, "the run screen, writing");
      await page.clock.runFor(30_000);
      await page.getByRole("button", { name: "Open the report" }).waitFor();
      await fitsWidth(page, "the run screen, ready");
      await showFits(page, "the run screen, ready");
      // The report, quotes beside.
      await freshStart(page);
      await openSampleDraft(page);
      await fitsWidth(page, "report");
      await part(page, "7.6").locator(".txt").click();
      await part(page, "7.6").getByRole("button", { name: /^Citation 27,/ }).first().click();
      await overQuotes(page).locator("mark.near").waitFor();
      await fitsWidth(page, "report, a source open");
      await pageFits(page, "report, a source open");
      await page.getByRole("tab", { name: /To do/ }).click();
      await page.getByRole("tabpanel").getByRole("button").first().click();
      await fitsWidth(page, "report, deciding");
      await pageFits(page, "report, deciding");
      await page.getByRole("button", { name: "Finalize…" }).click();
      await fitsWidth(page, "report, finalize");
      await pageFits(page, "report, finalize");
      // The classic report.
      await freshStart(page, { classic: true });
      await openSampleDraft(page);
      await fitsWidth(page, "review");
      await block(page, "7.6").getByRole("button", { name: /needs review/ }).click();
      await fitsWidth(page, "source not found");
      await page.getByRole("button", { name: /Decide items/ }).click();
      await fitsWidth(page, "deciding");
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "Finalize…" }).first().click();
      await fitsWidth(page, "finalize");
      await page.keyboard.press("Escape");
      for (const [link, ready] of [
        ["Source library", "Limits"],
        ["Lessons", "Lessons"],
      ] as const) {
        await page.getByRole("link", { name: link, exact: true }).click();
        await page.getByRole("heading", { name: ready }).first().waitFor();
        await fitsWidth(page, link);
      }
      await page.goto("/#/check");
      await page.getByText(/Ready for a demo/).waitFor();
      await fitsWidth(page, "check");
      await page.goto("/#/settings");
      await page.getByRole("switch", { name: "AWS models" }).click();
      await page.getByRole("switch", { name: "AWS models", checked: true }).waitFor();
      await fitsWidth(page, "settings, AWS models on");
      await page.getByRole("link", { name: "TraceBright, home" }).click();
      await page.getByRole("button", { name: /^Mode: / }).click();
      await page.getByRole("menu", { name: "Mode" }).getByText("$1.40 · Complex procedures").waitFor();
      await fitsWidth(page, "ask, on the AWS models");
      await freshStart(page, { search: "?case=credit" });
      await startRun(page);
      await page.clock.runFor(50_000);
      await page.getByText("OpenRouter credit has run out. Switch models in Settings.").waitFor();
      await fitsWidth(page, "the run screen, stopped for want of credit");
      await showFits(page, "the run screen, stopped for want of credit");
      await freshStart(page, { search: "?case=credit-reading" });
      await startRun(page);
      await page.clock.runFor(20_000);
      await page.getByRole("heading", { name: /^Stopped/ }).waitFor();
      await showFits(page, "the run screen, stopped while reading");
      // Stopped after sections were written: what was written can be opened.
      await freshStart(page, { search: "?case=fail" });
      await startRun(page);
      await page.clock.runFor(62_000);
      await page.getByRole("button", { name: "Open what was written" }).waitFor();
      await showFits(page, "the run screen, stopped after sections were written");
      // Many researchers: a row a topic, still in their space.
      await freshStart(page, { search: "?case=many" });
      await startRun(page);
      await page.clock.runFor(25_000);
      await page.getByText("18 researchers", { exact: true }).waitFor();
      await showFits(page, "the run screen, 18 researchers");
    });
  });
}

// A person may open the menu on a working screen: the run screen and the report then fit the narrower screen beside
// it, the report as it does at 1100 px.
test.describe("the working screens with the menu open, at 1280 by 720", () => {
  test.use({ viewport: { width: 1280, height: 720 } });
  test("the run screen and the report fit beside the open menu", async ({ page }) => {
    await page.clock.install();
    await freshStart(page);
    await page.evaluate(() => localStorage.setItem("tracebright.menu.working", "open"));
    await startRun(page);
    await page.clock.runFor(22_000);
    await page.getByText("8 researchers", { exact: true }).waitFor();
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveClass(/is-open/);
    await fitsWidth(page, "the run screen beside the open menu");
    await showFits(page, "the run screen beside the open menu");
    await page.clock.runFor(70_000);
    await page.getByRole("button", { name: "Open the report" }).click();
    await reportSummary(page).waitFor();
    await fitsWidth(page, "the report beside the open menu");
    await part(page, "7.6").locator(".txt").click();
    await part(page, "7.6").getByRole("button", { name: /^Citation \d+,/ }).first().click();
    await page.locator(".qb-page").waitFor();
    await fitsWidth(page, "the report beside the open menu, a source open");
    await pageFits(page, "the report beside the open menu, a source open");
  });
});

for (const height of [680, 720, 900]) {
  test(`in the classic report, deciding at 1280 by ${height}: the note and buttons never sit over the comparison`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height });
    await freshStart(page, { classic: true });
    await openSampleDraft(page);
    await page.getByRole("button", { name: /Decide items/ }).click();
    const card = lightTable(page).getByRole("region", { name: /Decide/ });
    const body = (await card.locator(".item-body").boundingBox())!;
    const decide = (await card.locator(".decide").boundingBox())!;
    expect(body.y + body.height).toBeLessThanOrEqual(decide.y + 1);
    await expect(card.getByRole("button", { name: "Mark resolved" })).toBeInViewport();
    await card.locator(".item-body").evaluate((el) => el.scrollTo(0, el.scrollHeight));
    await expect(card.getByRole("button", { name: "Use the source’s words" })).toBeInViewport();
  });
}

test.describe("the run screen at 1440 by 900", () => {
  test.use({ viewport: { width: 1440, height: 900 } });
  test("fits, reading and ready", async ({ page }) => {
    await page.clock.install();
    await freshStart(page);
    await startRun(page);
    await page.clock.runFor(22_000);
    await page.getByText("8 researchers", { exact: true }).waitFor();
    await showFits(page, "reading at 1440");
    await page.clock.runFor(70_000);
    await page.getByRole("button", { name: "Open the report" }).waitFor();
    await showFits(page, "ready at 1440");
  });
});

// At 150% zoom a 1280 by 720 projector is 853 by 480 and a 1366 by 768 laptop 911 by 512: the parts stand one under
// another, the page scrolls, nothing scrolls sideways, and the report still opens from the screen.
for (const size of [
  { width: 853, height: 480 },
  { width: 911, height: 512 },
]) {
  test(`the run screen is usable at 150% zoom (${size.width} by ${size.height})`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.clock.install();
    await freshStart(page);
    await startRun(page);
    await page.clock.runFor(22_000);
    await page.getByText("8 researchers", { exact: true }).waitFor();
    await fitsWidth(page, "the run screen at 150%");
    await expect(page.locator(".rs-time")).toBeInViewport();
    await page.clock.runFor(70_000);
    const open = page.getByRole("button", { name: "Open the report" });
    await open.scrollIntoViewIfNeeded();
    await expect(open).toBeInViewport();
    await fitsWidth(page, "the run screen at 150%, ready");
    await open.click();
    await reportSummary(page).waitFor();
  });
}

type Box = { x: number; y: number; w: number; h: number; t: number };

/** Every part of the run screen that has a place, by name, where it is. */
const places = (page: Page) =>
  page.evaluate(() =>
    Array.from(document.querySelectorAll<HTMLElement>("[data-pin]")).map((el) => {
      const r = el.getBoundingClientRect();
      return [el.dataset.pin!, r.x, r.y, r.width, r.height] as const;
    }),
  );

/** Each part's place the first time it is seen, and every time one is somewhere else later. */
function watchPlaces() {
  const first = new Map<string, Box>();
  const moved: string[] = [];
  const uneven: string[] = [];
  return {
    first,
    moved,
    uneven,
    take(seen: Awaited<ReturnType<typeof places>>, t: number) {
      // The three boxes share one top and one bottom, whatever the moment.
      const boxes = ["left", "mid", "right"].map((pin) => seen.find(([p]) => p === pin));
      if (boxes.every(Boolean)) {
        const tops = boxes.map((b) => b![2]);
        const bottoms = boxes.map((b) => b![2] + b![4]);
        if (Math.max(...tops) - Math.min(...tops) > 1 || Math.max(...bottoms) - Math.min(...bottoms) > 1) uneven.push(`at ${t} s: tops ${tops.map(Math.round)}, bottoms ${bottoms.map(Math.round)}`);
      } else uneven.push(`at ${t} s: a box is missing`);
      for (const [pin, x, y, w, h] of seen) {
        const was = first.get(pin);
        if (!was) first.set(pin, { x, y, w, h, t });
        else if (Math.abs(was.x - x) > 1 || Math.abs(was.y - y) > 1 || Math.abs(was.w - w) > 1 || Math.abs(was.h - h) > 1) {
          moved.push(`${pin} at ${t} s: ${Math.round(x)},${Math.round(y)} ${Math.round(w)}x${Math.round(h)}, was ${Math.round(was.x)},${Math.round(was.y)} ${Math.round(was.w)}x${Math.round(was.h)} at ${was.t} s`);
        }
      }
    },
  };
}

for (const size of [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
]) {
  test.describe(`nothing on the run screen moves, at ${size.width} by ${size.height}`, () => {
    test.use({ viewport: size, reducedMotion: "no-preference" });

    test("while a run is made, second by second to the end", async ({ page }) => {
      test.setTimeout(120_000);
      await page.clock.install();
      await freshStart(page);
      await startRun(page);
      const watch = watchPlaces();
      for (let t = 0; t <= 92; t += 1) {
        watch.take(await places(page), t);
        await page.clock.runFor(1000);
      }
      await page.getByRole("button", { name: "Open the report" }).waitFor();
      watch.take(await places(page), 93);
      expect(watch.moved).toEqual([]);
      expect(watch.uneven).toEqual([]);
      // The parts are all there: the columns, the card, the twelve sections, eight researchers, the strip.
      for (const pin of ["top", "library", "tallies", "card", "page", "time", "sec-1", "sec-3", "sec-12"]) expect(watch.first.has(pin), pin).toBe(true);
      expect([...watch.first.keys()].filter((k) => k.startsWith("row-"))).toHaveLength(8);
    });

    test("while a replay plays, moved on by its slider", async ({ page }) => {
      test.setTimeout(120_000);
      await freshStart(page);
      await openSampleDraft(page);
      await page.getByRole("link", { name: "Replay how it was made" }).click();
      const slider = page.getByRole("slider", { name: "Replay position" });
      await page.getByRole("button", { name: "Pause the replay" }).click();
      const watch = watchPlaces();
      for (let t = 0; t <= 90; t += 2) {
        await slider.fill(String(t));
        await page.waitForTimeout(60);
        watch.take(await places(page), t);
      }
      expect(watch.moved).toEqual([]);
      expect(watch.uneven).toEqual([]);
      expect(watch.first.has("sec-12")).toBe(true);
    });
  });
}
