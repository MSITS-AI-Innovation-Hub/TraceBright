// A guard so the page stays fast: the main clicks, walked twice in sample mode with every answer held back as long as
// a real round trip (?latency=). The second time, each screen must show its own content within a small budget, which
// only what the page already has can meet; and no click may ever leave the screen beside the menu empty.
import { expect, test, type Locator, type Page } from "@playwright/test";
import { freshStart, sideMenu } from "./helpers";
import { clickAndTime, CONTENT, type Timed } from "./timing";

/** Each answer waits this long, as the live API's round trip does. */
const LATENCY = 600;
/** The second visit must draw its content within this: well under one round trip. */
const BUDGET = 200;
/** The report draws a whole draft, a few hundred parts, so it is given more; still under one round trip. */
const REPORT_BUDGET = 450;

const menu = (page: Page, name: string) => sideMenu(page).getByRole("link", { name, exact: true });

interface Step {
  name: string;
  content: string;
  budget?: number;
  target: (page: Page) => Locator;
  /** Back to where the next step starts (a source opened over the report, a section over the Library). */
  after?: (page: Page) => Promise<void>;
}

const STEPS: Step[] = [
  { name: "Procedures", content: CONTENT.procedures, target: (p) => menu(p, "Procedures") },
  { name: "Drafts", content: CONTENT.drafts, target: (p) => menu(p, "Drafts") },
  {
    name: "Open a draft",
    content: CONTENT.report,
    budget: REPORT_BUDGET,
    target: (p) => p.getByRole("link", { name: /^Open Routine Case Review of OVR and OVRB Cases/ }).first(),
  },
  {
    name: "Open a source in the report",
    content: CONTENT.reportSource,
    target: (p) => p.locator("#block-7\\.6").getByRole("button", { name: /^Citation \d+,/ }).first(),
    after: async (p) => {
      await p.keyboard.press("Escape");
      await expect(p.locator(".qb-page")).toBeHidden();
    },
  },
  { name: "Library", content: CONTENT.library, target: (p) => menu(p, "Source library") },
  { name: "Open a source in the Library", content: CONTENT.librarySource, target: (p) => p.getByRole("button", { name: /^Open 34 CFR Part 361/ }) },
  {
    name: "Open a section",
    content: CONTENT.librarySection,
    target: (p) => p.locator(".lb-panel").getByRole("link", { name: /^361\.47/ }),
    after: async (p) => {
      await p.keyboard.press("Escape");
      await p.keyboard.press("Escape");
      await expect(p.locator(".lb-panel")).toBeHidden();
    },
  },
  { name: "Lessons", content: CONTENT.lessons, target: (p) => menu(p, "Lessons") },
  { name: "Methodology", content: CONTENT.methodology, target: (p) => menu(p, "Methodology") },
  { name: "Settings", content: CONTENT.settings, target: (p) => menu(p, "Settings") },
  { name: "Home", content: CONTENT.home, target: (p) => menu(p, "Home") },
];

test("every main screen shows its content at once the second time it is visited, and no click shows an empty frame", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await freshStart(page, { search: `?latency=${LATENCY}` });
  await page.locator(CONTENT.home).first().waitFor();
  const first: Record<string, Timed> = {};
  const second: Record<string, Timed> = {};
  for (const pass of [first, second]) {
    for (const step of STEPS) {
      pass[step.name] = await clickAndTime(page, step.target(page), step.content);
      await step.after?.(page);
    }
  }
  const table = STEPS.map((s) => `${s.name.padEnd(30)} ${String(first[s.name].ms).padStart(5)} ms  ${String(second[s.name].ms).padStart(5)} ms`).join("\n");
  test.info().annotations.push({ type: "time to content (first, second visit)", description: `\n${table}` });
  for (const step of STEPS) {
    expect(first[step.name].empty, `${step.name}: an empty frame on the first visit`).toBe(false);
    expect(second[step.name].empty, `${step.name}: an empty frame on the second visit`).toBe(false);
    expect(second[step.name].ms, `${step.name}: the second visit took ${second[step.name].ms} ms\n${table}`).toBeLessThanOrEqual(step.budget ?? BUDGET);
  }
});

test("a reload shows each screen from what the page kept, before the server has answered", async ({ page }) => {
  test.setTimeout(120_000);
  await freshStart(page);
  const SLOW = 8000; // after the reload every answer takes this long: what shows sooner was kept
  for (const [address, content] of [
    ["#/procedures", CONTENT.procedures],
    ["#/drafts", CONTENT.drafts],
    ["#/library", CONTENT.library],
    ["#/lessons", CONTENT.lessons],
    ["#/", CONTENT.home],
  ] as const) {
    await page.goto(`/${address}`);
    await page.locator(content).first().waitFor();
    await page.waitForTimeout(300);
    const started = Date.now();
    await page.goto(`/?latency=${SLOW}${address}`);
    await page.locator(content).first().waitFor({ timeout: SLOW - 1000 });
    expect(Date.now() - started, `${address} after a reload`).toBeLessThan(SLOW - 1000);
  }
});
