import { expect, type Page } from "@playwright/test";

/** A fresh browser: no saved runs, the sample key entered. `search` goes on the address (?speed=, ?case=);
 * `classic` opens reports in the classic view, as the switch in Settings does. */
export async function freshStart(page: Page, options: { key?: boolean; offline?: boolean; search?: string; classic?: boolean } = {}) {
  await page.goto("/");
  await page.evaluate(
    ({ key, offline, classic }) => {
      localStorage.clear();
      if (key) localStorage.setItem("tracebright.key", "sample");
      if (offline) localStorage.setItem("tracebright.sample.offline", "1");
      if (classic) localStorage.setItem("tracebright.reportView", "classic");
    },
    { key: options.key ?? true, offline: options.offline ?? false, classic: options.classic ?? false },
  );
  await page.goto(`/${options.search ?? ""}#/`);
  await page.reload();
}

export const REQUEST = "Draft a procedure for routine vocational rehabilitation case reviews";

/** Start a run from the request box; returns once the request has become the stage's opening line. */
export async function startRun(page: Page, request = REQUEST) {
  await page.getByLabel("What procedure do you need?").fill(request);
  await page.getByRole("button", { name: "Draft", exact: true }).click();
  await expect(page.locator("main .epigraph")).toHaveText(`“${request}”`);
}

/** Move the faked clock through the sample run (about 90 seconds) until the stage offers the report. */
export async function waitForReady(page: Page) {
  const open = page.getByRole("button", { name: "Open the report" });
  for (let i = 0; i < 40; i++) {
    if (await open.isVisible()) return;
    await page.clock.runFor(3000);
  }
  await open.waitFor();
}

/** The report has opened, in whichever view: its summary is there. */
export const reportSummary = (page: Page) => page.getByRole("heading", { name: "Before you rely on it" }).or(page.getByRole("group", { name: "Before you rely on it" }));

/** Run the sample to the end and open the report from the stage. */
export async function waitForDraft(page: Page) {
  await waitForReady(page);
  await page.getByRole("button", { name: "Open the report" }).click();
  await reportSummary(page).waitFor();
}

/** Open the finished sample draft from the Drafts page. */
export async function openSampleDraft(page: Page) {
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Drafts", exact: true }).click();
  await page.getByRole("link", { name: /^Open Routine Case Review of OVR and OVRB Cases/ }).first().click();
  await page.getByRole("heading", { level: 1, name: /Routine Case Review of OVR and OVRB Cases/ }).waitFor();
  await page.getByRole("complementary", { name: "Light table" }).or(page.getByRole("main", { name: "The report" })).waitFor();
}

/** In the report, quotes beside: a part, and what is open over the quotes column. */
export const part = (page: Page, id: string) => page.locator(`#block-${id.replace(/\./g, "\\.")}`);
export const overQuotes = (page: Page) => page.locator(".qb-page");

/** Open a draft that could not finish, from the Drafts page. */
export async function openFailedDraft(page: Page) {
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Drafts", exact: true }).click();
  await page.getByRole("row").filter({ hasText: "Could not finish" }).getByRole("link", { name: /^Open / }).click();
}

/** Attach an older draft in the request box, as a picked file would be, without a file picker. */
export async function attachOlderDraft(page: Page, name: string, bytes: number) {
  await page.locator('.ask-box input[type="file"]').evaluate(
    (input: HTMLInputElement, { name, bytes }) => {
      const files = new DataTransfer();
      files.items.add(new File(["a".repeat(bytes)], name, { type: "text/plain" }));
      input.files = files.files;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    },
    { name, bytes },
  );
}

/** Choose a file in the Source library's Add document dialog, as a picked file would be, without a file picker. */
export async function chooseDocument(page: Page, name: string) {
  await page.locator('.lb-dialog input[type="file"]').evaluate((input: HTMLInputElement, name) => {
    const files = new DataTransfer();
    files.items.add(new File(["Synthetic text."], name, { type: "text/plain" }));
    input.files = files.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }, name);
}

/** Back to the home page by the logo. */
export const goHome = (page: Page) => page.getByRole("link", { name: "TraceBright, home" }).click();

/** The side menu. */
export const sideMenu = (page: Page) => page.getByRole("navigation", { name: "Main" });

/** To the agency's procedures by the side menu. */
export async function goProcedures(page: Page) {
  await sideMenu(page).getByRole("link", { name: "Procedures", exact: true }).click();
  await page.getByRole("region", { name: "MDRS procedures" }).getByRole("listitem").first().waitFor();
}

/** Open the request box's mode menu; returns the menu. */
export async function openModes(page: Page) {
  await page.getByRole("button", { name: /^Mode: / }).click();
  return page.getByRole("menu", { name: "Mode" });
}

export const block = (page: Page, id: string) => page.locator(`#block-${id.replace(/\./g, "\\.")}`);
export const lightTable = (page: Page) => page.getByRole("complementary", { name: /Light table|The run|How TraceBright/ });
