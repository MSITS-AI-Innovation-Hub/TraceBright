// An automated accessibility check (axe: WCAG 2.1 A and AA, and best practice) on every screen and state.
// Any finding fails, not only serious ones.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { attachOlderDraft, block, chooseDocument, freshStart, goProcedures, lightTable, openFailedDraft, openModes, openSampleDraft, overQuotes, part, sideMenu, startRun, waitForDraft, waitForReady } from "./helpers";

// Panels fade in; check the settled page, not the first frames.
test.use({ reducedMotion: "reduce" });

async function check(page: Page, name: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"]).analyze();
  const report = results.violations.map((v) => `${v.impact} ${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`);
  expect(report, `${name} has accessibility findings`).toEqual([]);
}

test("access key", async ({ page }) => {
  await freshStart(page, { key: false });
  await page.getByLabel("Enter the access key your team gave you.").waitFor();
  await check(page, "access key");
  await page.getByRole("button", { name: "Continue" }).click();
  await check(page, "access key, empty");
});

test("asking, with the menus open, notes and an older draft, and the command menu", async ({ page }) => {
  await freshStart(page);
  await page.getByRole("region", { name: "Recent drafts" }).getByRole("listitem").first().waitFor();
  await check(page, "home, with the recent drafts");
  await openModes(page);
  await check(page, "ask, the mode menu open");
  await page.getByRole("menuitemradio", { name: "Expert" }).click();
  await page.getByRole("button", { name: "Add notes or an older draft" }).click();
  await page.getByRole("menu", { name: "Add" }).waitFor();
  await check(page, "ask, the add menu open");
  await page.getByRole("menuitem", { name: "Notes" }).click();
  await page.getByRole("textbox", { name: "Notes" }).fill("Two reviewers per district.");
  await attachOlderDraft(page, "older-draft.txt", 11);
  await page.getByText("older-draft.txt").waitFor();
  await check(page, "ask with notes and an older draft");
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByRole("dialog", { name: "Commands" }).waitFor();
  await check(page, "command menu");
});

test("watching, then reviewing in the classic report: source, comparison, decide, edit, finalize", async ({ page }) => {
  await page.clock.install();
  await freshStart(page, { classic: true });
  await startRun(page);
  await page.clock.runFor(2000);
  await page.getByText("6 searches · 24 sections").waitFor();
  await check(page, "the run screen, searching");
  await page.clock.runFor(20_000);
  await page.getByText("8 researchers", { exact: true }).waitFor();
  await check(page, "the run screen, reading");
  await page.clock.runFor(31_000);
  await page.locator(".rs-sec.is-ready").first().waitFor();
  await check(page, "the run screen, writing");
  await page.clock.runFor(27_000);
  await page.getByText("One more read of the whole draft", { exact: true }).waitFor();
  await check(page, "the run screen, the last read");
  await waitForReady(page);
  await check(page, "the run screen, ready");
  await waitForDraft(page);
  await check(page, "review");
  await block(page, "7.7").getByRole("button", { name: /34 CFR 361.47\(a\)\(9\)/ }).click();
  await lightTable(page).getByRole("heading", { name: "Record of services" }).waitFor();
  await check(page, "source, found word for word");
  await block(page, "7.6").getByRole("button", { name: /needs review/ }).click();
  await lightTable(page).getByRole("heading", { name: "Not found in this section" }).waitFor();
  await check(page, "source, not found");
  await block(page, "7.5").getByRole("button", { name: /34 CFR 361.41/ }).hover();
  await page.getByRole("tooltip").waitFor();
  await check(page, "quote peek");
  await page.keyboard.press("Escape");
  await page.getByRole("radio", { name: /Only parts to check/ }).check();
  await check(page, "only parts to check");
  await page.getByRole("radio", { name: "All parts" }).check();
  await page.getByRole("button", { name: /Decide items/ }).click();
  await lightTable(page).getByRole("region", { name: /Decide/ }).waitFor();
  await check(page, "deciding");
  await block(page, "7.2").getByRole("button", { name: "Edit step 7.2" }).click();
  await check(page, "editing");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Change step 7.3" }).click();
  await check(page, "step menu");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Finalize…" }).first().click();
  await lightTable(page).getByRole("dialog").waitFor();
  await check(page, "finalize");
  await lightTable(page).getByRole("button", { name: /^Finalize with/ }).click();
  await lightTable(page).getByRole("heading", { name: "Finalized by staff" }).waitFor();
  await check(page, "finalized");
});

test("a run that could not finish, and one saved before reading progress was kept", async ({ page }) => {
  await page.clock.install();
  await freshStart(page);
  await openFailedDraft(page);
  await page.getByRole("heading", { name: /^Stopped/ }).waitFor();
  await check(page, "failed run");
  await freshStart(page, { search: "?case=fail" });
  await startRun(page);
  await page.clock.runFor(62_000);
  await page.getByRole("button", { name: "Open what was written" }).waitFor();
  await check(page, "stopped after sections were written");
  await freshStart(page, { search: "?case=lost" });
  await startRun(page);
  await page.clock.runFor(30_000);
  await page.locator(".rs-row.is-failed").waitFor();
  await check(page, "a researcher that stopped");
  await page.goto("/?case=old#/runs/sample-new-procedure/made");
  await page.getByRole("heading", { name: /^Ready/ }).waitFor();
  await check(page, "older run, on the run screen");
  await freshStart(page, { search: "?legacy=1" });
  await openSampleDraft(page);
  await check(page, "older run");
  await page.goto("/?legacy=1#/runs/sample-new-procedure/made");
  await page.getByRole("heading", { name: "The draft is ready" }).waitFor();
  await check(page, "older run, on its stage");
});

test("cannot reach the server", async ({ page }) => {
  await freshStart(page);
  await openSampleDraft(page);
  await page.evaluate(() => localStorage.setItem("tracebright.sample.offline", "1"));
  await part(page, "7.1").locator(".txt").dblclick();
  await page.keyboard.type(" x");
  await page.keyboard.press("Enter");
  await page.getByText("Not saved, trying again").waitFor();
  await check(page, "offline");
});

test("library and lessons", async ({ page }) => {
  await freshStart(page);
  await page.getByRole("link", { name: "Source library", exact: true }).click();
  await page.getByRole("group", { name: "The library in figures" }).waitFor();
  await check(page, "library");
  await page.getByRole("button", { name: "Standing: All" }).click();
  await check(page, "library, the standing menu open");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Open 34 CFR Part 361/ }).click();
  await page.getByRole("region", { name: "34 CFR Part 361" }).getByRole("listitem").first().waitFor();
  await check(page, "library, a source open with its sections");
  await page.getByRole("searchbox", { name: "Find a section of 34 CFR Part 361" }).fill("record");
  await page.getByRole("link", { name: /^361\.47/ }).click();
  await page.getByLabel("34 CFR 361.47, the stored words").waitFor();
  await check(page, "library, a section's words open");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Mississippi", exact: true }).click();
  await check(page, "library, a group folded");
  await page.getByRole("searchbox", { name: "Find a source" }).fill("zzzz");
  await check(page, "library, nothing found");
  await page.getByRole("link", { name: "Lessons", exact: true }).click();
  await page.getByRole("button", { name: "Remove" }).click();
  await check(page, "lessons");
});

test("the library at its real size: 237 sources, filtered, a source open", async ({ page }) => {
  await freshStart(page, { search: "?case=library" });
  await page.getByRole("link", { name: "Source library", exact: true }).click();
  await page.getByRole("group", { name: "The library in figures" }).waitFor();
  await check(page, "library, 237 sources");
  await page.getByRole("searchbox", { name: "Find a source" }).fill("audit");
  await page.getByRole("button", { name: "Origin: All" }).click();
  await page.getByRole("menuitemradio", { name: /^Federal/ }).click();
  await check(page, "library, filtered");
  await page.getByRole("button", { name: /^Open Single Audit Act/ }).click();
  await page.getByRole("region", { name: /^Single Audit Act/ }).getByRole("listitem").first().waitFor();
  await check(page, "library, a source with its sections open");
});

test("adding a document: the dialog, a refusal, the document open with its sections, and its removal asked", async ({ page }) => {
  await freshStart(page);
  await page.getByRole("link", { name: "Source library", exact: true }).click();
  await page.getByRole("group", { name: "The library in figures" }).waitFor();
  await page.getByRole("button", { name: "Add document" }).click();
  const dialog = page.getByRole("dialog", { name: "Add document" });
  await check(page, "library, the add document dialog");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await dialog.getByText("Choose a file first.").waitFor();
  await check(page, "library, the dialog refusing");
  await chooseDocument(page, "district-monitoring-guide.txt");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  const panel = page.getByRole("region", { name: "District monitoring guide" });
  await panel.getByRole("listitem").first().waitFor();
  await check(page, "library, a document staff added, open");
  await panel.getByRole("button", { name: "Remove" }).click();
  await check(page, "library, its removal asked");
});

test("help on open items, in the classic report", async ({ page }) => {
  await page.clock.install();
  await freshStart(page, { classic: true });
  await openSampleDraft(page);
  await block(page, "7.p1").click();
  await lightTable(page).getByRole("button", { name: "Look for a source" }).click();
  await check(page, "looking for a source");
  await page.clock.runFor(13_000);
  await lightTable(page).getByRole("region", { name: "Sources that could support this part" }).waitFor();
  await check(page, "suggested sources");
  await block(page, "7.6").getByRole("button", { name: /needs review/ }).click();
  await lightTable(page).getByRole("button", { name: "Use the source’s words" }).click();
  await check(page, "quote being checked");
});

test("a replay of a run", async ({ page }) => {
  await freshStart(page);
  await openSampleDraft(page);
  await page.getByRole("link", { name: "Replay how it was made" }).click();
  await page.getByRole("group", { name: "Replay", exact: true }).waitFor();
  await page.getByRole("slider", { name: "Replay position" }).fill("60");
  await check(page, "replay");
  await page.getByRole("slider", { name: "Replay position" }).fill("200");
  await page.getByRole("heading", { name: /^Ready/ }).waitFor();
  await check(page, "replay, at its end");
  await page.goto("/#/runs/sample-new-procedure");
  await page.getByRole("link", { name: /^Made in/ }).focus();
  await check(page, "how it was made, its line and cost note");
});

test("settings: AWS models off, on, and a refusal; a draft stopped for want of credit", async ({ page }) => {
  await page.clock.install();
  await freshStart(page);
  await page.goto("/#/settings");
  await page.getByRole("switch", { name: "AWS models" }).waitFor();
  await check(page, "settings, AWS models off");
  await page.getByRole("switch", { name: "AWS models" }).click();
  await page.getByRole("switch", { name: "AWS models", checked: true }).waitFor();
  await check(page, "settings, AWS models on");
  await freshStart(page, { search: "?case=refuse" });
  await page.goto("/?case=refuse#/settings");
  await page.getByRole("switch", { name: "AWS models", checked: true }).click();
  await page.getByRole("alert").filter({ hasText: "cannot be used right now" }).waitFor();
  await check(page, "settings, refused");
  await freshStart(page, { search: "?case=credit" });
  await startRun(page);
  await page.clock.runFor(50_000);
  await page.getByText("OpenRouter credit has run out. Switch models in Settings.").waitFor();
  await check(page, "the stage, stopped for want of credit");
});

test("check before a demo, in Settings and on its own page", async ({ page }) => {
  await freshStart(page);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Run check" }).click();
  await page.getByText(/Ready for a demo/).waitFor();
  await check(page, "check before a demo, in Settings");
  await page.goto("/#/check");
  await page.getByText(/Ready for a demo/).waitFor();
  await check(page, "check before a demo");
});

test("Procedures, with the mode menu, a history open and a version about to be withdrawn", async ({ page }) => {
  await freshStart(page);
  await goProcedures(page);
  await check(page, "procedures");
  await page.getByRole("button", { name: /^Mode: / }).click();
  await page.getByRole("menu", { name: "Mode" }).waitFor();
  await check(page, "procedures, the mode menu open");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "History of Annual risk assessment" }).click();
  const history = page.getByRole("region", { name: "History of Annual risk assessment" });
  await history.getByRole("listitem").first().waitFor();
  await check(page, "the board, a history open");
  await history.getByRole("button", { name: /^Withdraw this version/ }).click();
  await history.getByRole("group", { name: /^Withdraw / }).waitFor();
  await check(page, "the board, withdrawing a version");
});

test("the side menu: open, folded to a rail with a name shown, and as a drawer on a narrow window", async ({ page }) => {
  await freshStart(page);
  await check(page, "the side menu, open");
  await page.getByRole("button", { name: "Collapse the menu" }).click();
  await sideMenu(page).getByRole("link", { name: "Source library", exact: true }).hover();
  await check(page, "the side menu, a rail, a name shown");
  await openSampleDraft(page);
  await check(page, "the report, the menu a rail");
  await page.setViewportSize({ width: 853, height: 533 });
  await page.getByRole("button", { name: "Open the menu" }).click();
  await sideMenu(page).getByRole("group", { name: "Recents" }).waitFor();
  await check(page, "the side menu, a drawer");
});

test("drafts and methodology", async ({ page }) => {
  await freshStart(page);
  await page.getByRole("link", { name: "Drafts", exact: true }).click();
  await page.getByRole("table").waitFor();
  await check(page, "drafts");
  await page.getByRole("link", { name: /^Open Annual Internal Audit Risk Assessment/ }).first().focus();
  await page.getByRole("button", { name: /^Archive / }).waitFor();
  await check(page, "drafts, a row in focus");
  await page.getByRole("link", { name: /^Open Annual Internal Audit Risk Assessment/ }).last().focus();
  await page.getByRole("button", { name: /^Withdraw this version/ }).click();
  await page.getByRole("group", { name: /^Withdraw / }).waitFor();
  await check(page, "drafts, withdrawing a current version");
  await page.keyboard.press("Escape");
  await page.getByRole("switch", { name: "Show archived" }).click();
  await page.getByText("Test Procedure").waitFor();
  await page.getByRole("link", { name: /^Open Test Procedure/ }).focus();
  await page.getByRole("button", { name: /^Unarchive / }).waitFor();
  await check(page, "drafts, archived shown");
  await page.getByRole("searchbox", { name: "Search drafts" }).fill("zzzz");
  await page.getByText("No draft matches").waitFor();
  await check(page, "drafts, nothing found");
  await page.getByRole("link", { name: "Methodology", exact: true }).click();
  await page.getByText("sections, stored word for word").waitFor();
  await check(page, "methodology");
});

test("a projector and a tablet", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await freshStart(page);
  await openSampleDraft(page);
  await check(page, "review at 1280");
  await page.setViewportSize({ width: 820, height: 1180 });
  await check(page, "review at tablet width");
});

test("the report, quotes beside: the summary, a part in focus, both kinds of source, deciding, editing, help, finalizing", async ({ page }) => {
  await page.clock.install();
  await freshStart(page);
  await openSampleDraft(page);
  await check(page, "report, top with the summary");
  await part(page, "7.6").locator(".txt").click();
  await check(page, "report, a part in focus with its actions");
  await part(page, "7.6").getByRole("button", { name: /^Citation 7,/ }).first().click();
  await overQuotes(page).locator("mark.lit").waitFor();
  await check(page, "report, a found citation open");
  await part(page, "7.6").getByRole("button", { name: /^Citation 27,/ }).first().click();
  await overQuotes(page).locator("mark.near").waitFor();
  await check(page, "report, a citation that needs review open");
  await page.getByRole("tab", { name: /To do/ }).click();
  await page.getByRole("tabpanel").getByRole("button").first().click();
  await check(page, "report, the To do tab and an item to decide");
  await page.keyboard.press("?");
  await check(page, "report, the keys");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await part(page, "7.p1").locator(".txt").click();
  await part(page, "7.p1").getByRole("button", { name: "Look for a source" }).click();
  await overQuotes(page).getByRole("button", { name: "Look for a source" }).click();
  await page.clock.runFor(13_000);
  await overQuotes(page).getByRole("region", { name: "Sources that could support this part" }).waitFor();
  await check(page, "report, suggested sources");
  await part(page, "7.2").locator(".txt").dblclick();
  await check(page, "report, editing a part");
  await page.keyboard.press("Escape");
  await part(page, "7.2").getByRole("button", { name: "More for Step 7.2" }).click();
  await check(page, "report, a part's More menu");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Finalize…" }).click();
  await overQuotes(page).getByRole("dialog").waitFor();
  await check(page, "report, finalize");
  await overQuotes(page).getByRole("button", { name: /^Finalize with/ }).click();
  await overQuotes(page).getByRole("heading", { name: "Finalized by staff" }).waitFor();
  await check(page, "report, finalized");
});

test("settings, with the classic report view switch", async ({ page }) => {
  await freshStart(page);
  await page.goto("/#/settings");
  await page.getByRole("switch", { name: "Classic report view" }).click();
  await page.getByRole("switch", { name: "Classic report view", checked: true }).waitFor();
  await check(page, "settings, classic report view on");
});
