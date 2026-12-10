// A real run through the page: request, the live run, the draft, a source on the light table, an item decided,
// an edit, finalize, Word.
// Needs `python -m api.local` running with Bedrock access. REAL_RUN_ID=<id> reviews an existing run instead.
import { expect, test, type Page } from "@playwright/test";
declare const process: { env: Record<string, string | undefined> };

const DIR = "screenshots/real";
const REQUEST =
  process.env.REAL_REQUEST ??
  "Please draft a procedure for our routine case reviews of OVR and OVRB cases. It should cover how auditors select cases, review them and report findings.";
const KEY = process.env.REAL_KEY ?? "local";

async function shot(page: Page, name: string, fullPage = false) {
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${DIR}/${name}.png`, fullPage });
  console.log(`${new Date().toISOString().slice(11, 19)} ${name}`);
}

test("a real run, reviewed and finalized through the page", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));

  await page.goto("/");
  await page.evaluate((key) => localStorage.setItem("tracebright.key", key), KEY);

  if (process.env.REAL_RUN_ID) {
    await page.goto(`/#/runs/${process.env.REAL_RUN_ID}`);
    await page.reload();
  } else {
    await page.goto("/#/");
    await page.reload();
    await page.getByLabel("What procedure do you need?").fill(REQUEST);
    await shot(page, "01-home-request");
    await page.getByRole("button", { name: "Draft", exact: true }).click();
  }
  const seen = new Set<string>();
  const stages: [string, string][] = [
    ["Planning the research", "02-watch-planning"],
    ["Reading the library", "03-watch-reading"],
    ["Writing the draft", "04-watch-writing"],
    ["Checking every quote", "05-watch-checking"],
  ];
  const ready = page.getByRole("button", { name: "Open the report" });
  const failed = page.getByText("TraceBright could not finish this draft.");
  for (let i = 0; i < 20 * 60; i++) {
    if ((await ready.isVisible()) || (await failed.isVisible())) break;
    const now = (await page.locator(".stage-words").first().textContent({ timeout: 1000 }).catch(() => "")) ?? "";
    for (const [words, name] of stages) {
      if (now.includes(words) && !seen.has(name)) {
        seen.add(name);
        await shot(page, name);
      }
    }
    await page.waitForTimeout(1000);
  }
  if (await failed.isVisible()) {
    await shot(page, "99-failed");
    throw new Error("The run failed: see screenshots/real/99-failed.png");
  }
  await expect(ready).toBeVisible({ timeout: 60_000 });
  await shot(page, "06-watch-ready");
  await ready.click();
  await expect(page.getByRole("heading", { name: "Before you rely on it" })).toBeVisible();
  await shot(page, "10-draft-top");
  const table = page.getByRole("complementary", { name: "Light table" });

  const practice = page.locator("button.mk-practice");
  if (await practice.count()) {
    await practice.first().scrollIntoViewIfNeeded();
    await practice.first().click();
    await shot(page, "13-lesson-applied");
    await page.keyboard.press("Escape");
  }

  const tick = page.locator('[id^="block-7."]').getByRole("button", { name: /^Citation, .*found word for word/ }).first();
  await tick.scrollIntoViewIfNeeded();
  await tick.click();
  await expect(table.locator("mark.is-sel").first()).toBeVisible({ timeout: 15_000 });
  await shot(page, "15-source-on-the-light-table");
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: /Decide items/ }).click();
  const decide = table.getByRole("region", { name: /Decide/ });
  await expect(decide).toBeVisible();
  await decide.getByLabel(/Your note/).fill("Checked with the Director of Program Evaluation.");
  await shot(page, "17-deciding");
  await decide.getByRole("button", { name: "Mark resolved" }).click();
  await decide.getByRole("button", { name: "Stop deciding" }).click();

  const step = page.locator('[id^="block-7."]').first();
  await step.scrollIntoViewIfNeeded();
  await step.getByRole("button", { name: /^Edit / }).click();
  await page.keyboard.press("End");
  await page.keyboard.type(" The District Manager is told one week before the review starts.");
  await page.keyboard.press("Enter");
  await expect(step.getByText(/Edited by staff/)).toBeVisible();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 15_000 });
  await shot(page, "19-edited-step");

  await page.getByRole("button", { name: "Finalize…" }).first().click();
  const dialog = table.getByRole("dialog", { name: "Finalize this procedure?" });
  await expect(dialog).toBeVisible();
  await shot(page, "20-finalize");
  await dialog.getByRole("button", { name: /^Finalize/ }).click();
  await expect(table.getByRole("heading", { name: "Finalized by staff" })).toBeVisible({ timeout: 30_000 });
  await shot(page, "21-finalized");

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download Word" }).first().click();
  const download = await downloading;
  await download.saveAs(`${DIR}/draft.docx`);
  expect(download.suggestedFilename()).toMatch(/\.docx$/);

  await page.getByRole("link", { name: "Lessons", exact: true }).click();
  await shot(page, "22-lessons-page");
  expect(errors.filter((e) => !e.includes("favicon"))).toEqual([]);
});
