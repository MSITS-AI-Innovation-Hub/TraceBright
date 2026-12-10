// A picture of every screen and state, at 1440 by 900 (the design size) and 1280 by 720 (a projector),
// into screenshots/. Sample data only.
import { test, type Page } from "@playwright/test";
import { attachOlderDraft, block, freshStart, goProcedures, lightTable, openSampleDraft, overQuotes, part, reportSummary, startRun, waitForReady } from "./helpers";

const SIZES = [
  { width: 1440, height: 900 },
  { width: 1280, height: 720 },
];

test.use({ reducedMotion: "reduce" });

async function shot(page: Page, name: string, width: number) {
  await page.waitForTimeout(250);
  await page.mouse.move(0, 0);
  await page.screenshot({ path: `screenshots/${width}/${name}.png` });
}

const scrollTo = (page: Page, id: string, at: "start" | "center" = "start") =>
  page.evaluate(
    ({ id, at }) => {
      const wrap = document.querySelector(".sheet-wrap")!;
      const el = document.getElementById(id)!;
      wrap.scrollTop += el.getBoundingClientRect().top - wrap.getBoundingClientRect().top - (at === "center" ? wrap.clientHeight / 3 : 24);
    },
    { id, at },
  );

for (const size of SIZES) {
  const w = size.width;
  test.describe(`at ${w} by ${size.height}`, () => {
    test.use({ viewport: size });

    test("access key", async ({ page }) => {
      await freshStart(page, { key: false });
      await page.getByLabel("Enter the access key your team gave you.").waitFor();
      await shot(page, "01-access-key", w);
      await page.getByLabel("Enter the access key your team gave you.").fill("wrong");
      await page.getByRole("button", { name: "Continue" }).click();
      await page.getByText("That key was not accepted.").waitFor();
      await shot(page, "02-access-key-rejected", w);
    });

    test("asking", async ({ page }) => {
      await freshStart(page);
      await page.getByRole("region", { name: "Recent drafts" }).getByRole("listitem").first().waitFor();
      await shot(page, "03-home", w);
      await page.getByRole("button", { name: "Collapse the menu" }).click();
      // Reached by the keyboard, a page on the rail shows its name.
      await page.getByRole("button", { name: "Open the menu" }).focus();
      await page.keyboard.press("Tab");
      await page.keyboard.press("Tab");
      await page.waitForTimeout(250);
      await page.screenshot({ path: `screenshots/${w}/03a-home-menu-folded-a-name-shown.png` });
      await page.getByRole("button", { name: "Open the menu" }).click();
      await goProcedures(page);
      await shot(page, "03b-procedures", w);
      await page.getByRole("button", { name: "History of Annual risk assessment" }).click();
      const history = page.getByRole("region", { name: "History of Annual risk assessment" });
      await history.getByRole("listitem").first().waitFor();
      await history.getByRole("button", { name: /^Withdraw this version/ }).click();
      await history.getByRole("group", { name: /^Withdraw / }).waitFor();
      await shot(page, "03c-procedures-history-withdraw-a-version", w);
      await page.getByRole("link", { name: "TraceBright, home" }).click();
      await page.getByLabel("What procedure do you need?").waitFor();
      await page.getByRole("button", { name: /^Mode: / }).click();
      await shot(page, "04-ask-mode-menu", w);
      await page.getByRole("menuitemradio", { name: "Expert" }).click();
      await page.getByRole("button", { name: "Add notes or an older draft" }).click();
      await shot(page, "04a-ask-add-menu", w);
      await page.getByRole("menuitem", { name: "Notes" }).click();
      await page.getByLabel("What procedure do you need?").fill("Draft a procedure for routine vocational rehabilitation case reviews");
      await page.getByRole("textbox", { name: "Notes" }).fill("Two reviewers per district. The older version sampled 10 cases a quarter.");
      await attachOlderDraft(page, "case-review-procedure-2019.txt", 48_000);
      await shot(page, "04b-ask-notes-and-older-draft", w);
      await page.getByRole("link", { name: "Drafts", exact: true }).click();
      await page.getByRole("table").waitFor();
      await shot(page, "05-drafts", w);
      await page.getByRole("link", { name: "Methodology", exact: true }).click();
      await page.getByText("sections, stored word for word").waitFor();
      await shot(page, "05a-methodology", w);
      await page.evaluate(() => localStorage.setItem("tracebright.samples.v1", JSON.stringify({ runs: [], learned: [], removed: [], counter: 0 })));
      await page.goto("/#/drafts");
      await page.reload();
      await page.getByText("No drafts yet").first().waitFor();
      await shot(page, "05b-drafts-none-yet", w);
    });

    test("watching a draft being made on the stage, then the classic report", async ({ page }) => {
      await page.clock.install();
      await freshStart(page, { classic: true });
      await startRun(page);
      await page.clock.runFor(1300);
      await shot(page, "06-stage-0m01-searching", w);
      await page.clock.runFor(20_700);
      await shot(page, "07-stage-0m22-reading-in-parallel", w);
      await page.clock.runFor(25_000);
      await shot(page, "08-stage-0m47-six-writers", w);
      await page.clock.runFor(6_000);
      await shot(page, "09-stage-0m53-first-sections-pass-the-check", w);
      await page.clock.runFor(10_000);
      await shot(page, "10-stage-1m03-writing-and-landing", w);
      await page.clock.runFor(16_000);
      await shot(page, "10b-stage-1m19-checking-every-quote", w);
      await waitForReady(page);
      await page.clock.runFor(1000);
      await shot(page, "10c-stage-ready-open-the-report", w);
      await page.getByRole("button", { name: "Open the report" }).click();
      await page.getByRole("heading", { name: "Before you rely on it" }).waitFor();
      await page.evaluate(() => document.querySelector(".sheet-wrap")!.scrollTo(0, 0));
      await shot(page, "11-ready-before-you-rely-on-it", w);
      await page.getByRole("link", { name: /^Made in/ }).click();
      await page.getByRole("heading", { name: /^Ready/ }).waitFor();
      await shot(page, "11b-how-it-was-made-the-run-drawn", w);
      await page.getByRole("button", { name: "Open the report" }).click();
      await page.getByRole("heading", { name: "Before you rely on it" }).waitFor();
      await scrollTo(page, "block-7.1");
      await block(page, "7.1").getByRole("button", { name: /MDRS practice/ }).click();
      await lightTable(page).getByRole("region", { name: "MDRS practice" }).waitFor();
      await shot(page, "12-mdrs-practice", w);
    });

    test("the sources on the light table, in the classic report", async ({ page }) => {
      await freshStart(page, { classic: true });
      await openSampleDraft(page);
      await scrollTo(page, "block-7.4");
      await shot(page, "13-review-procedure", w);
      await block(page, "7.5").getByRole("button", { name: /34 CFR 361.41/ }).hover();
      await page.getByRole("tooltip").waitFor();
      await page.waitForTimeout(150);
      await page.screenshot({ path: `screenshots/${w}/14-quote-shown-on-hover.png` });
      await block(page, "7.6").getByRole("button", { name: /34 CFR 361.45\(e\)/ }).click();
      await lightTable(page).getByRole("heading", { name: "Development of the individualized plan for employment" }).waitFor();
      await shot(page, "15-source-found-word-for-word", w);
      await block(page, "7.6").getByRole("button", { name: /needs review/ }).click();
      await lightTable(page).getByRole("heading", { name: "Not found in this section" }).waitFor();
      await shot(page, "16-source-not-found-compared", w);
      await scrollTo(page, "block-3.b1", "center");
      await block(page, "3.b1").getByRole("button", { name: /25-65-9/ }).click();
      await lightTable(page).getByRole("heading", { name: "Internal audit of directors and staff" }).waitFor();
      await shot(page, "17-source-older-edition", w);
      await scrollTo(page, "block-7.4", "center");
      await block(page, "7.4").getByRole("button", { name: /Rule 1.1.4/ }).click();
      await lightTable(page).getByRole("heading", { name: "Case File Documentation" }).waitFor();
      await shot(page, "18-source-status-not-confirmed", w);
      await page.keyboard.press("Escape");
      await page.evaluate(() => document.querySelector(".light")!.scrollTo(0, 99999));
      await lightTable(page).getByRole("group", { name: "Where the quotes come from" }).getByRole("button", { name: /34 CFR 361.45.*open the source/ }).first().click();
      await lightTable(page).getByText("4 quotes from this section").waitFor();
      await shot(page, "19-map-section-opened", w);
    });

    test("deciding and editing, in the classic report", async ({ page }) => {
      await page.clock.install();
      await freshStart(page, { classic: true });
      await openSampleDraft(page);
      await page.getByRole("radio", { name: /Only parts to check/ }).check();
      await page.evaluate(() => document.querySelector(".sheet-wrap")!.scrollTo(0, 0));
      await shot(page, "20-only-parts-to-check", w);
      await page.getByRole("radio", { name: "All parts" }).check();
      await scrollTo(page, "sec-12");
      await shot(page, "21-section-12-for-staff-review", w);
      await page.getByRole("button", { name: /Decide items/ }).click();
      await lightTable(page).getByRole("region", { name: /Decide/ }).waitFor();
      await shot(page, "22-decide-first-item", w);
      const decide = lightTable(page).getByRole("region", { name: /Decide/ });
      await decide.getByLabel(/Your note/).fill("Checked the quote against § 361.45 myself.");
      await shot(page, "23-decide-with-a-note", w);
      await decide.getByRole("button", { name: "Mark resolved" }).click();
      await shot(page, "24-decide-next-item", w);
      await page.keyboard.press("j");
      await page.keyboard.press("j");
      await shot(page, "25-decide-question-for-staff", w);
      await decide.getByRole("button", { name: "Stop deciding" }).click();

      await scrollTo(page, "block-7.2", "center");
      await block(page, "7.2").getByRole("button", { name: "Edit step 7.2" }).click();
      await page.keyboard.press("End");
      await page.keyboard.type(" The District Manager is told one week before the review starts.");
      await shot(page, "26-editing-a-step", w);
      await page.keyboard.press("Enter");
      await page.clock.runFor(1500);
      await page.getByText("Saved", { exact: true }).waitFor();
      await shot(page, "27-edited-and-checked-again", w);
      await page.getByRole("button", { name: "Change step 7.2" }).click();
      await shot(page, "28-step-menu", w);
      await page.keyboard.press("Escape");

      await page.getByRole("button", { name: "Finalize…" }).first().click();
      await lightTable(page).getByRole("dialog").waitFor();
      await shot(page, "29-finalize", w);
      await lightTable(page).getByRole("button", { name: /^Finalize with/ }).click();
      await lightTable(page).getByRole("heading", { name: "Finalized by staff" }).waitFor();
      await page.evaluate(() => document.querySelector(".sheet-wrap")!.scrollTo(0, 0));
      await shot(page, "30-finalized", w);
      await page.keyboard.press("ControlOrMeta+k");
      await page.getByRole("combobox").fill("sec");
      await shot(page, "31-command-menu", w);
    });

    test("settings, a draft made on the AWS models, and a draft stopped for want of credit", async ({ page }) => {
      await page.clock.install();
      await freshStart(page);
      await page.goto("/#/settings");
      await page.getByRole("switch", { name: "AWS models" }).waitFor();
      await shot(page, "50-settings-aws-models-off", w);
      await page.getByRole("switch", { name: "AWS models" }).click();
      await page.getByRole("switch", { name: "AWS models", checked: true }).waitFor();
      await shot(page, "51-settings-aws-models-on", w);
      await page.getByRole("link", { name: "TraceBright, home" }).click();
      await page.getByRole("button", { name: /^Mode: / }).click();
      await page.getByRole("menu", { name: "Mode" }).getByText("$1.40 · Complex procedures").waitFor();
      await shot(page, "52-ask-on-the-aws-models", w);
      await page.keyboard.press("Escape");
      await startRun(page);
      await waitForReady(page);
      await page.clock.runFor(1000);
      await shot(page, "53-made-on-the-aws-models-ready", w);
      await page.getByRole("button", { name: "Open the report" }).click();
      await reportSummary(page).waitFor();
      await shot(page, "54-made-on-the-aws-models-report", w);
      await freshStart(page, { search: "?case=credit" });
      await startRun(page);
      await page.clock.runFor(50_000);
      await page.getByText("OpenRouter credit has run out. Switch models in Settings.").waitFor();
      await shot(page, "55-stopped-credit-ran-out", w);
      await freshStart(page, { search: "?case=credit-reading" });
      await startRun(page);
      await page.clock.runFor(20_000);
      await page.getByRole("heading", { name: /^Stopped/ }).waitFor();
      await shot(page, "55b-stopped-while-reading-credit-ran-out", w);
    });

    test("the report, quotes beside", async ({ page }) => {
      await page.clock.install();
      await freshStart(page);
      await openSampleDraft(page);
      await page.waitForTimeout(600);
      await shot(page, "60-report-top-summary", w);
      const to = (id: string) =>
        page.evaluate((id) => {
          const box = document.querySelector(".qb-stage")!;
          const el = document.getElementById(id)!;
          box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - 20;
        }, id);
      await to("block-7.4");
      await shot(page, "61-report-procedure", w);
      await part(page, "7.6").locator(".txt").click();
      await shot(page, "62-report-part-in-focus-actions", w);
      await part(page, "7.6").getByRole("button", { name: /^Citation 7,/ }).first().click();
      await overQuotes(page).locator("mark.lit").waitFor();
      await shot(page, "63-report-citation-found", w);
      await part(page, "7.6").getByRole("button", { name: /^Citation 27,/ }).first().click();
      await overQuotes(page).locator("mark.near").waitFor();
      await shot(page, "64-report-citation-needs-review", w);
      await page.getByRole("tab", { name: /To do/ }).click();
      await page.getByRole("tabpanel").getByRole("button").first().click();
      await overQuotes(page).getByLabel(/Note, optional/).fill("Checked the quote against § 361.45 myself.");
      await shot(page, "65-report-to-do-deciding", w);
      await page.keyboard.press("Escape");
      await overQuotes(page).getByRole("button", { name: /Mark resolved/ }).click();
      await page.keyboard.press("Escape");
      await to("block-7.1");
      await part(page, "7.2").locator(".txt").dblclick();
      await page.keyboard.press("End");
      await page.keyboard.type(" The District Manager is told one week before the review starts.");
      await shot(page, "66-report-editing", w);
      await page.keyboard.press("Enter");
      await page.clock.runFor(1500);
      await page.getByText("Saved", { exact: true }).waitFor();
      await shot(page, "67-report-edited-and-re-checked", w);
      await page.getByRole("button", { name: "Finalize…" }).click();
      await overQuotes(page).getByRole("dialog").waitFor();
      await shot(page, "68-report-finalize", w);
      await overQuotes(page).getByRole("button", { name: /^Finalize with/ }).click();
      await overQuotes(page).getByRole("heading", { name: "Finalized by staff" }).waitFor();
      await shot(page, "69-report-finalized", w);
      await page.goto("/#/settings");
      await page.getByRole("switch", { name: "Classic report view" }).waitFor();
      await shot(page, "70-settings-classic-report-view", w);
    });

    test("the stage when a run is slow, switches model, or stops", async ({ page }) => {
      await page.clock.install();
      await freshStart(page, { search: "?case=slow" });
      await startRun(page);
      await page.clock.runFor(44_000);
      await page.getByText("Found earlier", { exact: true }).waitFor();
      await shot(page, "32b-stage-still-reading", w);
      await freshStart(page, { search: "?case=switch" });
      await startRun(page);
      await page.clock.runFor(36_000);
      await page.getByText("Professional · Models: Opus 4.6, Sonnet 4.6", { exact: true }).waitFor();
      await shot(page, "32c-stage-model-switched-at-the-daily-limit", w);
      await freshStart(page, { search: "?case=fail" });
      await startRun(page);
      await page.clock.runFor(62_000);
      await page.getByRole("button", { name: "Open what was written" }).waitFor();
      await shot(page, "32d-stage-stopped-while-writing", w);
      await freshStart(page, { search: "?case=many" });
      await startRun(page);
      await page.clock.runFor(30_000);
      await shot(page, "32e-stage-18-researchers-a-topic-a-row", w);
      await freshStart(page, { search: "?case=lost" });
      await startRun(page);
      await page.clock.runFor(30_000);
      await shot(page, "32f-stage-a-researcher-stopped", w);
    });

    test("edge states", async ({ page }) => {
      await freshStart(page);
      await page.getByRole("link", { name: "Drafts", exact: true }).click();
      await page.getByRole("row").filter({ hasText: "Could not finish" }).getByRole("link", { name: /^Open / }).click();
      await page.getByRole("heading", { name: /^Stopped/ }).waitFor();
      await shot(page, "32-could-not-finish", w);
      await page.goto("/#/runs/not-a-run");
      await page.getByRole("heading", { name: "This draft could not be opened" }).waitFor();
      await shot(page, "33-draft-not-found", w);

      await freshStart(page, { classic: true });
      await openSampleDraft(page);
      await page.evaluate(() => localStorage.setItem("tracebright.sample.offline", "1"));
      await scrollTo(page, "block-7.1", "center");
      await block(page, "7.1").getByRole("button", { name: "Edit step 7.1" }).click();
      await page.keyboard.type(" (draft)");
      await page.keyboard.press("Enter");
      await page.getByText("Not saved, trying again").waitFor();
      await shot(page, "34-cannot-reach-the-server", w);

      await freshStart(page, { search: "?legacy=1", classic: true });
      await openSampleDraft(page);
      await page.evaluate(() => document.querySelector(".light")!.scrollTo(0, 99999));
      await shot(page, "35-older-run-without-reading-progress", w);
      await page.goto("/?legacy=1#/runs/sample-new-procedure/made");
      await page.getByRole("heading", { name: "The draft is ready" }).waitFor();
      await shot(page, "35b-older-run-on-its-stage", w);
      await page.goto("/?case=old#/runs/sample-new-procedure/made");
      await page.getByRole("heading", { name: /^Ready/ }).waitFor();
      await shot(page, "35c-older-run-on-the-run-screen", w);

      await freshStart(page, { search: "?case=clear", classic: true });
      await openSampleDraft(page);
      await shot(page, "36-nothing-left-to-decide", w);

      await freshStart(page, { search: "?case=long", classic: true });
      await openSampleDraft(page);
      await shot(page, "37-long-title-and-150-quotes", w);
      await scrollTo(page, "block-3.b4", "center");
      await block(page, "3.b4").getByRole("button", { name: /^Citation/ }).first().click();
      await shot(page, "38-step-with-27-citations", w);
    });

    test("library and lessons", async ({ page }) => {
      await freshStart(page);
      await page.getByRole("link", { name: "Source library", exact: true }).click();
      await page.getByRole("group", { name: "The library in figures" }).waitFor();
      await shot(page, "39-library", w);
      await page.getByRole("searchbox", { name: "Find a source" }).fill("audit");
      await shot(page, "40-library-search", w);
      await page.goto("/#/library/34-cfr-361");
      await page.getByRole("region", { name: "34 CFR Part 361" }).getByRole("listitem").first().waitFor();
      await shot(page, "40a-library-a-source-and-its-sections", w);
      await page.getByRole("searchbox", { name: "Find a section of 34 CFR Part 361" }).fill("record");
      await page.getByRole("link", { name: /^361\.47/ }).click();
      await page.getByLabel("34 CFR 361.47, the stored words").waitFor();
      await shot(page, "40b-library-a-section-open", w);
      await page.getByRole("link", { name: "Lessons", exact: true }).click();
      await page.getByRole("button", { name: "Remove" }).waitFor();
      await shot(page, "41-lessons", w);
      await page.getByRole("button", { name: "Remove" }).click();
      await shot(page, "42-lessons-remove-confirm", w);
      await page.getByRole("button", { name: "Remove lesson" }).click();
      await page.getByText("Nothing learned yet.").waitFor();
      await shot(page, "43-lessons-empty", w);
      await freshStart(page, { classic: true });
      await page.clock.install();
      await openSampleDraft(page);
      await scrollTo(page, "block-7.p1", "center");
      await block(page, "7.p1").click();
      await lightTable(page).getByRole("button", { name: "Look for a source" }).click();
      await shot(page, "46-looking-for-a-source", w);
      await page.clock.runFor(13_000);
      await lightTable(page).getByRole("region", { name: "Sources that could support this part" }).waitFor();
      await shot(page, "47-suggested-sources", w);
      await lightTable(page).getByRole("button", { name: "Add this source" }).first().click();
      await page.clock.runFor(1500);
      await page.getByText("Saved", { exact: true }).waitFor();
      await shot(page, "48-source-added-and-checked", w);
      await scrollTo(page, "block-7.6", "center");
      await block(page, "7.6").getByRole("button", { name: /needs review/ }).click();
      await lightTable(page).getByRole("button", { name: "Use the source’s words" }).click();
      await page.clock.runFor(1500);
      await shot(page, "49-used-the-source-words", w);
      await page.goto("/#/runs/sample-new-procedure/replay");
      await page.getByRole("group", { name: "Replay", exact: true }).waitFor();
      await page.getByRole("button", { name: "Pause the replay" }).click();
      await page.getByRole("slider", { name: "Replay position" }).fill("62");
      await shot(page, "45-replay-of-a-run", w);
      await page.getByRole("slider", { name: "Replay position" }).fill("200");
      await page.getByRole("heading", { name: /^Ready/ }).waitFor();
      await shot(page, "45b-replay-ends-on-the-stage", w);
      await page.goto("/#/check");
      await page.getByText(/Ready for a demo/).waitFor();
      await shot(page, "44-check-before-a-demo", w);
    });
  });
}
