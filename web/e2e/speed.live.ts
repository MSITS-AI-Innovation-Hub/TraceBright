// Time to content on the real data: a local build of the page pointed at the live API, signed in with the access key
// read from the key file at run time (never printed). It walks the main clicks twice (first visit, then second),
// then reloads each screen, and prints a table. It starts no draft and changes nothing: it only opens and reads.
//   npx playwright test -c playwright.speed.config.ts
// Kept out of the default run; see playwright.speed.config.ts.
import { test, type Locator, type Page } from "@playwright/test";
import { clickAndTime, CONTENT, reloadAndTime, type Timed } from "./timing";

declare const process: { env: Record<string, string | undefined> };

/** A person's pointer rests on a link a moment before the click. */
const HOVER = Number(process.env.TB_SPEED_HOVER ?? 100);

const menu = (page: Page) => page.getByRole("navigation", { name: "Main" });
const go = (page: Page, name: string) => menu(page).getByRole("link", { name, exact: true });

interface Step {
  name: string;
  content: string;
  /** What to click, from where the walk is. */
  target: (page: Page) => Locator;
}

const STEPS: Step[] = [
  { name: "Procedures", content: CONTENT.procedures, target: (p) => go(p, "Procedures") },
  { name: "Drafts", content: CONTENT.drafts, target: (p) => go(p, "Drafts") },
  {
    name: "Open a draft",
    content: CONTENT.report,
    // The newest draft that has finished, from the Drafts list.
    target: (p) => p.locator(".dp-row").filter({ hasNot: p.locator(".tag", { hasText: /Drafting|Could not finish/ }) }).first().getByRole("link", { name: /^Open / }),
  },
  { name: "Open a source (report)", content: CONTENT.reportSource, target: (p) => p.getByRole("button", { name: /^Citation \d+,/ }).first() },
  { name: "Library", content: CONTENT.library, target: (p) => go(p, "Source library") },
  { name: "Open a source (Library)", content: CONTENT.librarySource, target: (p) => p.locator(".lb-row").nth(2).getByRole("button", { name: /^Open / }) },
  { name: "Open a section", content: CONTENT.librarySection, target: (p) => p.locator(".lb-panel .lb-sec").nth(1) },
  { name: "Lessons", content: CONTENT.lessons, target: (p) => go(p, "Lessons") },
  { name: "Methodology", content: CONTENT.methodology, target: (p) => go(p, "Methodology") },
  { name: "Settings", content: CONTENT.settings, target: (p) => go(p, "Settings") },
  { name: "Home", content: CONTENT.home, target: (p) => go(p, "Home") },
];

const cell = (t: Timed | number | undefined) =>
  t === undefined ? "–" : typeof t === "number" ? `${t} ms` : `${t.ms} ms${t.empty ? " (empty frame)" : ""}`;

test("time to content on the live data: each main click, first and second visit, and after a reload", async ({ page }) => {
  test.setTimeout(15 * 60_000);
  const key = process.env.TB_SPEED_KEY;
  if (!key) throw new Error("The access key was not read; run with -c playwright.speed.config.ts.");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.locator("#access-key").fill(key);
  const signIn = page.getByRole("button", { name: "Continue" });
  const first: Record<string, Timed> = {};
  first["Sign in to Home"] = await clickAndTime(page, signIn, ".home-card", { hover: 0 });

  const second: Record<string, Timed> = {};
  for (const pass of [first, second]) {
    for (const step of STEPS) {
      // The source in the report opens over the quotes; the next step leaves it with Escape.
      pass[step.name] = await clickAndTime(page, step.target(page), step.content, { hover: HOVER });
      if (step.name === "Open a source (report)" || step.name === "Open a section") await page.keyboard.press("Escape");
      if (step.name === "Open a section") await page.keyboard.press("Escape");
      await page.waitForTimeout(400);
    }
  }

  // A reload of each screen by its address: what a refresh costs.
  const reloads: Record<string, number> = {};
  const addresses: [string, string, string][] = [
    ["Home", "#/", CONTENT.home],
    ["Procedures", "#/procedures", CONTENT.procedures],
    ["Drafts", "#/drafts", CONTENT.drafts],
    ["Library", "#/library", CONTENT.library],
    ["Lessons", "#/lessons", CONTENT.lessons],
    ["Methodology", "#/methodology", CONTENT.methodology],
    ["Settings", "#/settings", CONTENT.settings],
  ];
  await go(page, "Drafts").click();
  await page.locator(CONTENT.drafts).first().waitFor();
  const draftLink = await STEPS[2].target(page).getAttribute("href");
  if (draftLink) addresses.splice(3, 0, ["Open a draft", draftLink, CONTENT.report]);
  for (const [name, address, content] of addresses) {
    await page.evaluate((a) => (window.location.hash = a), address);
    await page.locator(content).first().waitFor({ timeout: 20_000 });
    await page.waitForTimeout(300);
    reloads[name] = await reloadAndTime(page, content);
  }

  const names = ["Sign in to Home", ...STEPS.map((s) => s.name)];
  const reloadOf = (name: string) => reloads[name === "Sign in to Home" ? "" : name];
  const lines = [
    `| Click | First visit | Second visit | Reload |`,
    `|---|---|---|---|`,
    ...names.map((n) => `| ${n} | ${cell(first[n])} | ${cell(second[n])} | ${cell(reloadOf(n))} |`),
  ];
  console.log(`\nTime to content (hover ${HOVER} ms before each click)\n${lines.join("\n")}\n`);
});
