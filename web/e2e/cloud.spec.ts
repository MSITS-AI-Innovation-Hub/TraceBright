// The five new-user tasks on the deployed page, each tried first the way a newcomer would (by the words on
// screen), with a note wherever that first try does not work. Screenshots go to screenshots/cloud/; notes and
// timings are printed at the end.
import { expect, test, type Locator, type Page } from "@playwright/test";
declare const process: { env: Record<string, string | undefined> };

const DIR = process.env.CLOUD_SHOTS ?? "screenshots/cloud";
const KEY = process.env.CLOUD_KEY ?? "";
const REQUEST =
  "Please draft a procedure for our routine case reviews of OVR and OVRB cases. It should cover how auditors select cases, review them and report findings.";
const notes: string[] = [];
const timings: string[] = [];
const started = Date.now();

async function shot(page: Page, name: string, fullPage = false) {
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${DIR}/${name}.png`, fullPage });
}

function stamp(what: string) {
  timings.push(`${Math.round((Date.now() - started) / 1000)} s: ${what}`);
}

/** The newcomer's first guess; if it is not there, note it and use the known control. */
async function find(task: string, guess: Locator, fallback: Locator, why: string): Promise<Locator> {
  if (await guess.first().waitFor({ state: "visible", timeout: 5000 }).then(() => true, () => false)) return guess.first();
  notes.push(`${task}: ${why}`);
  return fallback.first();
}

test.afterAll(() => {
  console.log(["NEW-USER NOTES", ...notes.map((n) => `- ${n}`), "TIMINGS", ...timings.map((t) => `- ${t}`)].join("\n"));
});

test("five new-user tasks on the deployed page", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));

  await page.goto("/");
  await expect(page.getByLabel("Enter the access key your team gave you.")).toBeVisible({ timeout: 30_000 });
  await shot(page, "01-access-key");
  await page.getByLabel("Enter the access key your team gave you.").fill("wrong-key");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("alert")).toContainText("not accepted");
  await shot(page, "02-access-key-rejected");
  await page.getByLabel("Enter the access key your team gave you.").fill(KEY);
  await page.getByRole("button", { name: "Continue" }).click();
  stamp("signed in");

  // Task 1: request a procedure.
  if (process.env.CLOUD_RUN_ID) {
    await page.goto(`/#/runs/${process.env.CLOUD_RUN_ID}`);
  } else {
    const box = await find("Request", page.getByRole("textbox", { name: /procedure/i }),
      page.getByLabel("What procedure do you need?"), "the request box is not labelled with the word 'procedure'");
    await box.fill(REQUEST);
    await shot(page, "03-home-request");
    const go = await find("Request", page.getByRole("button", { name: /^(draft|start|create)/i }),
      page.getByRole("button", { name: "Draft", exact: true }), "no button says draft, start or create");
    await go.click();
    stamp("request sent");

    // Task 2: say what the page is doing while they wait.
    const doing = page.locator(".stage-words").first();
    await expect(doing).toBeVisible({ timeout: 60_000 });
    await shot(page, "04-watch");
    const seen = new Set<string>();
    const ready = page.getByRole("button", { name: "Open the report" });
    const failed = page.getByText("TraceBright could not finish this draft.");
    for (let i = 0; i < 20 * 60; i++) {
      if ((await ready.isVisible()) || (await failed.isVisible())) break;
      const now = ((await doing.textContent({ timeout: 1000 }).catch(() => "")) ?? "").trim();
      const sections = ((await page.locator(".sc-draft .sc-h span").textContent({ timeout: 1000 }).catch(() => "")) ?? "").trim();
      const stage = `${now}; ${sections}`;
      if (!seen.has(stage)) {
        seen.add(stage);
        stamp(`watching: ${stage}`);
        if (seen.size <= 8) await shot(page, `05-watch-${seen.size}`);
      }
      await page.waitForTimeout(1000);
    }
    if (await failed.isVisible()) {
      await shot(page, "99-failed");
      throw new Error("The run failed on the deployed page");
    }
    // Ready: the stage stays, and the report opens when asked.
    await shot(page, "05-watch-ready");
    await ready.click();
  }
  await expect(page.getByRole("heading", { name: "Before you rely on it" })).toBeVisible({ timeout: 120_000 });
  stamp("draft shown");
  await shot(page, "06-draft-top");
  const table = page.getByRole("complementary", { name: "Light table" });
  const practice = page.locator("button.mk-practice");
  if (await practice.count()) {
    await practice.first().scrollIntoViewIfNeeded();
    await shot(page, "07c-lesson-applied");
  }

  // Task 3: find where one step comes from.
  const tickName = /^Citation, .*found word for word/;
  const step = page.locator('[id^="block-7."]').filter({ has: page.getByRole("button", { name: tickName }) }).first();
  await step.scrollIntoViewIfNeeded();
  await shot(page, "08-step");
  const tick = await find("Source", step.getByRole("button", { name: /source|where.*from/i }),
    step.getByRole("button", { name: tickName }), "nothing on a step says 'source'; the lit citations under the step text are the way in");
  await tick.click();
  await expect(table.locator("mark.is-sel").first()).toBeVisible({ timeout: 15_000 });
  await shot(page, "09-source");
  stamp("source of a step shown");
  await page.keyboard.press("Escape");

  // Task 4: resolve one open item.
  const decideButton = await find("Item", page.getByRole("button", { name: /open items?$/i }),
    page.getByRole("button", { name: /Decide items/ }), "the button to the open items says 'Decide items'");
  await decideButton.click();
  const decide = table.getByRole("region", { name: /Decide/ });
  await expect(decide).toBeVisible();
  await decide.getByLabel(/Your note/).fill("Checked with the Director of Program Evaluation.");
  await shot(page, "11-deciding");
  await decide.getByRole("button", { name: "Mark resolved" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 20_000 });
  stamp("item resolved");
  await shot(page, "12-item-resolved");

  // Task 5: download the Word file.
  const word = await find("Word", page.getByRole("button", { name: /word/i }),
    page.getByRole("button", { name: "Download Word" }), "no button mentions Word");
  const downloading = page.waitForEvent("download", { timeout: 60_000 });
  await word.click();
  const download = await downloading;
  expect(download.suggestedFilename()).toMatch(/\.docx$/);
  await download.saveAs(`${DIR}/draft.docx`);
  stamp("Word file downloaded");

  await page.goto("/#/library");
  await shot(page, "13-library");
  await page.goto("/#/lessons");
  await shot(page, "14-lessons");
  expect(errors).toEqual([]);
});
