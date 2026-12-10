// The whole task on the sample files: ask, watch the draft fill in place, open a quote's source, decide
// an item, edit a step, finalize, download Word.
import { expect, test } from "@playwright/test";
import { block, freshStart, goHome, goProcedures, lightTable, openFailedDraft, openModes, openSampleDraft, overQuotes, part, reportSummary, REQUEST, sideMenu, startRun, waitForDraft, waitForReady } from "./helpers";

test("in the classic report, a staff member drafts, reviews and finalizes a procedure", async ({ page }) => {
  await page.clock.install();
  await freshStart(page, { key: false, classic: true });

  await page.getByLabel("Enter the access key your team gave you.").fill("sample");
  await page.getByRole("button", { name: "Continue" }).click();

  await startRun(page);
  // While it is made, the run is the screen: the library, the check in the middle, the draft's twelve sections.
  await expect(page.locator(".rs-sec")).toHaveCount(12);
  await expect(page.locator(".rs-card")).toContainText("Request received");

  await page.clock.runFor(20_000);
  await expect(page.getByText("8 researchers", { exact: true })).toBeVisible();
  await expect(page.locator(".rs-row")).toHaveCount(8);
  await expect(page.locator(".rs-row").first()).toContainText("Federal VR case requirements (1 of 3)");
  await expect(page.locator(".rs-tally").first()).toContainText("refused by code");

  await page.clock.runFor(33_000);
  await expect(page.getByText("Routine Case Review of OVR and OVRB Cases", { exact: true })).toBeVisible();
  await expect(page.locator(".rs-sec.is-ready")).toHaveCount(3);
  await expect(page.locator(".rs-cap")).toContainText("writers at once");

  await waitForDraft(page);
  await expect(page.getByText("Advisory draft").first()).toBeVisible();
  await expect(lightTable(page).getByRole("region", { name: "Before you rely on it" })).toContainText("49 of 50 quotes found word for word");
  // What made it, in a few words, beside the made-in line.
  await expect(page.locator(".story-made")).toHaveText("Professional · Model: Haiku 5.5");

  const tick = block(page, "7.7").getByRole("button", { name: /Citation, 34 CFR 361.47\(a\)\(9\), found word for word/ });
  await tick.hover();
  await expect(page.getByRole("tooltip")).toContainText("compensated at or above the minimum wage");
  await tick.click();
  const source = lightTable(page);
  await expect(source.getByRole("heading", { name: "Record of services" })).toBeVisible();
  await expect(source.locator("mark.is-sel")).toContainText("compensated at or above the minimum wage");
  await expect(source.locator("mark.is-sel")).toBeInViewport();
  await expect(page.locator(".trace g")).toHaveAttribute("visibility", "visible");
  await page.keyboard.press("Escape");
  await expect(lightTable(page).getByRole("heading", { name: "Before you rely on it" })).toBeVisible();
  await expect(tick).toBeFocused();

  await page.getByRole("button", { name: /Decide items/ }).click();
  const decide = lightTable(page).getByRole("region", { name: /Decide/ });
  await expect(decide).toContainText("1 of 21");
  await expect(decide).toContainText("Quote not found");
  await expect(block(page, "7.6")).toBeInViewport();
  await decide.getByLabel(/Your note/).fill("Checked the quote against § 361.45 myself.");
  await decide.getByRole("button", { name: "Mark resolved" }).click();
  await expect(decide).toContainText("2 of 21");
  await expect(decide).toContainText("1 decided");
  await expect(page.getByRole("button", { name: /Decide items/ })).toContainText("20");
  await decide.getByRole("button", { name: "Stop deciding" }).click();

  await block(page, "7.2").getByRole("button", { name: "Edit step 7.2" }).click();
  await page.keyboard.press("End");
  await page.keyboard.type(" The District Manager is told one week before the review starts.");
  await page.keyboard.press("Enter");
  await expect(block(page, "7.2").getByText(/Edited by staff/)).toBeVisible();
  await page.clock.runFor(1500);
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Finalize…" }).first().click();
  const dialog = lightTable(page).getByRole("dialog", { name: "Finalize this procedure?" });
  await expect(dialog).toContainText("20 items are still open");
  await expect(dialog).toContainText("TraceBright will remember 1 of your edits");
  await dialog.getByRole("button", { name: "Finalize with 20 open items" }).click();
  await expect(lightTable(page).getByRole("heading", { name: "Finalized by staff" })).toBeVisible();
  await expect(block(page, "7.2").getByRole("button", { name: /^Edit/ })).toHaveCount(0);

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download Word" }).first().click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe("Routine Case Review of OVR and OVRB Cases.doc");

  await page.getByRole("link", { name: "Drafts", exact: true }).click();
  await expect(page.getByRole("row", { name: /Routine Case Review of OVR and OVRB Cases/ }).filter({ hasText: "Finalized" })).toHaveCount(1);
});

test("the side menu's words lead to Drafts, where a draft is found and opened, to Methodology, and to the check in Settings", async ({ page }) => {
  await freshStart(page);
  const main = sideMenu(page);
  await expect(main.locator(".side-link")).toHaveText(["Home", "Procedures", "Drafts", "Source library", "Lessons", "Methodology", "Settings"]);
  await expect(main.getByRole("link", { name: "Home", exact: true })).toHaveAttribute("aria-current", "page");
  // Recents: the newest drafts by title, each opening it, and View all.
  const recents = main.getByRole("group", { name: "Recents" });
  await expect(recents.getByRole("link").first()).toHaveText("Routine Case Review of OVR and OVRB Cases");
  await expect(recents.getByRole("link").last()).toHaveText("View all");
  await main.getByRole("link", { name: "Drafts", exact: true }).click();
  await expect(main.getByRole("link", { name: "Drafts", exact: true })).toHaveAttribute("aria-current", "page");
  // Drafts by procedure, each under its name and division, then own requests.
  await expect(page.getByRole("columnheader", { name: /^Routine case review/ })).toHaveText("Routine case reviewCase reviews");
  await expect(page.getByRole("row", { name: /Routine Case Review of OVR and OVRB Cases/ })).toContainText("Drafted · 21 open");
  await page.getByRole("searchbox", { name: "Search drafts" }).fill("OVRB");
  await expect(page.getByRole("link", { name: /^Open / })).toHaveCount(1);
  await page.getByRole("link", { name: /^Open / }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Routine Case Review of OVR and OVRB Cases" })).toBeVisible();
  // The draft open is marked in Recents once the menu is opened on the report.
  await page.getByRole("button", { name: "Open the menu" }).click();
  await expect(main.getByRole("group", { name: "Recents" }).getByRole("link", { name: "Routine Case Review of OVR and OVRB Cases" })).toHaveAttribute("aria-current", "page");
  await main.getByRole("link", { name: "Methodology", exact: true }).click();
  await expect(page.getByRole("img", { name: "From request to draft, in seven steps" })).toBeVisible();
  await main.getByRole("link", { name: "Home", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "What procedure do you need?" })).toBeVisible();
  await main.getByRole("link", { name: "Methodology", exact: true }).click();
  await expect(page.getByRole("region", { name: "The library" })).toContainText("sections, stored word for word");
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Run check" }).click();
  await expect(page.getByText(/^Ready for a demo/)).toBeVisible();
});

test("the home page: the mark as tall as the question's capitals and on their baseline, the box in the middle, three recent drafts", async ({ page }) => {
  for (const size of [
    { width: 1280, height: 720 },
    { width: 1440, height: 900 },
  ]) {
    await page.setViewportSize(size);
    await freshStart(page);
    await page.getByRole("region", { name: "Recent drafts" }).getByRole("listitem").first().waitFor();
    await page.evaluate(() => document.fonts.ready);
    const m = await page.evaluate(() => {
      const h1 = document.querySelector<HTMLElement>(".composer-h")!;
      const label = h1.querySelector("label")!;
      // The baseline: a box of no height set on it.
      const probe = document.createElement("span");
      probe.style.cssText = "display:inline-block;width:0;height:0;vertical-align:baseline";
      label.appendChild(probe);
      const baseline = probe.getBoundingClientRect().top;
      probe.remove();
      // The capitals' height, from the font as drawn: the top of a W above the baseline.
      const css = getComputedStyle(label);
      const ctx = document.createElement("canvas").getContext("2d")!;
      ctx.font = `${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
      const cap = ctx.measureText("W").actualBoundingBoxAscent;
      const mark = h1.querySelector(".composer-mark")!.getBoundingClientRect();
      const box = document.querySelector(".ask-box")!.getBoundingClientRect();
      const cards = document.querySelector(".home-recent")!.getBoundingClientRect();
      const ask = document.querySelector(".home-ask")!.getBoundingClientRect();
      return { baseline, cap, top: mark.top, bottom: mark.bottom, left: mark.right, text: label.getBoundingClientRect().left, above: h1.getBoundingClientRect().top - ask.top, below: ask.bottom - box.bottom, cards: cards.top, sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    });
    expect(Math.abs(m.bottom - m.baseline), `the mark sits on the baseline at ${size.width}`).toBeLessThanOrEqual(0.5);
    expect(Math.abs(m.top - (m.baseline - m.cap)), `the mark is as tall as the capitals at ${size.width}`).toBeLessThanOrEqual(0.5);
    expect(m.text).toBeGreaterThan(m.left);
    // The question and the box are in the middle of the space above the recent drafts.
    expect(Math.abs(m.above - m.below), `the box is centred above the drafts at ${size.width}`).toBeLessThanOrEqual(30);
    expect(m.sideways).toBeLessThanOrEqual(0);
    await expect(page.getByRole("region", { name: "Recent drafts" }).getByRole("listitem")).toHaveCount(3);
  }
});

test("at 150% zoom the home page, Procedures, Drafts and Methodology stay usable, the menu a rail that opens as a drawer", async ({ page }) => {
  await page.setViewportSize({ width: 853, height: 533 });
  await freshStart(page);
  const sideways = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  await expect(page.getByRole("button", { name: "Draft", exact: true })).toBeInViewport();
  const modes = await openModes(page);
  await expect(modes.getByRole("menuitemradio", { name: "Expert" })).toBeInViewport();
  await page.keyboard.press("Escape");
  expect(await sideways()).toBeLessThanOrEqual(0);
  // The menu is a rail; its control lays it over the page, and Escape closes it.
  await expect(sideMenu(page)).toHaveClass(/is-rail/);
  await page.getByRole("button", { name: "Open the menu" }).click();
  await expect(sideMenu(page)).toHaveClass(/is-drawer/);
  await expect(sideMenu(page).getByRole("group", { name: "Recents" })).toBeInViewport();
  expect(await sideways()).toBeLessThanOrEqual(0);
  await page.keyboard.press("Escape");
  await expect(sideMenu(page)).toHaveClass(/is-rail/);
  await expect(page.getByRole("button", { name: "Open the menu" })).toBeFocused();
  await goProcedures(page);
  await page.getByRole("button", { name: "Draft Vendor payment review" }).scrollIntoViewIfNeeded();
  await expect(page.getByRole("button", { name: "Draft Vendor payment review" })).toBeInViewport();
  expect(await sideways()).toBeLessThanOrEqual(0);
  // A procedure's history opens under its row, its Open buttons in reach.
  await page.getByRole("button", { name: "History of Annual risk assessment" }).click();
  const history = page.getByRole("region", { name: "History of Annual risk assessment" });
  await history.getByRole("link", { name: "Open Finalized Nov 20, 2026, the current version" }).scrollIntoViewIfNeeded();
  await expect(history.getByRole("link", { name: "Open Finalized Nov 20, 2026, the current version" })).toBeInViewport();
  expect(await sideways()).toBeLessThanOrEqual(0);
  await sideMenu(page).getByRole("link", { name: "Drafts", exact: true }).click();
  await expect(page.getByRole("link", { name: /^Open Routine Case Review/ })).toBeInViewport();
  expect(await sideways()).toBeLessThanOrEqual(0);
  await page.getByRole("switch", { name: "Show archived" }).click();
  await page.getByRole("link", { name: /^Open Test Procedure/ }).focus();
  await expect(page.getByRole("button", { name: /^Unarchive Test Procedure/ })).toBeInViewport();
  expect(await sideways()).toBeLessThanOrEqual(0);
  await sideMenu(page).getByRole("link", { name: "Methodology", exact: true }).click();
  await expect(page.getByRole("img", { name: "From request to draft, in seven steps" })).toBeVisible();
  expect(await sideways()).toBeLessThanOrEqual(0);
});

test("the side menu folds to a rail of named icons and opens again, remembered for each kind of screen, moving nothing but by its own width", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await freshStart(page);
  const menu = sideMenu(page);
  await expect(menu).toHaveClass(/is-open/);
  const width = async () => (await menu.boundingBox())!.width;
  const open = await width();
  const box = async () => (await page.locator(".ask-box").boundingBox())!;
  const before = await box();
  await page.getByRole("button", { name: "Collapse the menu" }).click();
  await expect(menu).toHaveClass(/is-rail/);
  await page.waitForTimeout(300);
  const rail = await width();
  expect(open - rail).toBeGreaterThan(150);
  // The box keeps its width and moves by half the menu's change, as the middle of the screen does.
  const after = await box();
  expect(Math.abs(after.width - before.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(after.x - before.x + (open - rail) / 2)).toBeLessThanOrEqual(1);
  expect(Math.abs(after.y - before.y)).toBeLessThanOrEqual(1);
  // On the rail each page is named on hover and on focus.
  const library = menu.getByRole("link", { name: "Source library", exact: true });
  await library.hover();
  await expect(library.locator(".side-label")).toHaveCSS("opacity", "1");
  await page.mouse.move(700, 450);
  await page.getByRole("link", { name: "TraceBright, home" }).focus();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(menu.getByRole("link", { name: "Home", exact: true }).locator(".side-label")).toHaveCSS("opacity", "1");
  // Remembered on this computer for the pages; a draft opens with the rail, and the report keeps its parts in place
  // as the menu opens there, moving only by the menu's width.
  await page.reload();
  await expect(menu).toHaveClass(/is-rail/);
  await openSampleDraft(page);
  await expect(menu).toHaveClass(/is-rail/);
  const paper = page.locator(".qb-paper");
  const head = async () => (await page.getByRole("heading", { level: 1 }).boundingBox())!;
  const [p0, h0] = [(await paper.boundingBox())!, await head()];
  await page.getByRole("button", { name: "Open the menu" }).click();
  await expect(menu).toHaveClass(/is-open/);
  await page.waitForTimeout(300);
  const [p1, h1] = [(await paper.boundingBox())!, await head()];
  const grew = (await width()) - rail;
  // The paper keeps its right edge (to the few pixels of its centring) and its height; it narrows by no more than the
  // menu grew.
  expect(Math.abs(p1.x + p1.width - (p0.x + p0.width))).toBeLessThanOrEqual(4);
  expect(Math.abs(h1.y - h0.y)).toBeLessThanOrEqual(1);
  expect(p0.width - p1.width).toBeLessThanOrEqual(grew + 1);
  await page.reload();
  await expect(menu).toHaveClass(/is-open/);
  await sideMenu(page).getByRole("link", { name: "Source library", exact: true }).click();
  await expect(menu).toHaveClass(/is-rail/);
});

test("the skip link lands on the screen beside the menu, on a page and on a draft", async ({ page }) => {
  await freshStart(page);
  await page.goto("/#/drafts");
  await page.getByRole("table").waitFor();
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to the document" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main")).toBeFocused();
  await openSampleDraft(page);
  // Still the first thing the keyboard reaches, before the menu.
  expect(await page.evaluate(() => document.querySelector("a[href], button")?.textContent)).toBe("Skip to the document");
  await page.getByRole("link", { name: "Skip to the document" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main")).toBeFocused();
  await expect(page.locator("#main")).toHaveAccessibleName("The report");
});

test("the Library: the figures, a search and a filter that never move the page, a source opened beside the list, the limits", async ({ page }) => {
  await freshStart(page, { search: "?case=library" });
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Source library", exact: true }).click();
  const band = page.getByRole("group", { name: "The library in figures" });
  await expect(band).toContainText("Sources237");
  await expect(band).toContainText("Sections6,484");
  const search = page.getByRole("searchbox", { name: "Find a source" });
  const before = [await band.boundingBox(), await search.boundingBox()];
  await search.fill("audit");
  const count = page.getByRole("search").getByRole("status");
  await expect(count).toHaveText(/^\d+ of 237$/);
  await page.getByRole("button", { name: "Standing: All" }).click();
  await page.getByRole("menuitemradio", { name: /^In force/ }).click();
  await expect(page.getByRole("button", { name: "Standing: In force" })).toBeFocused();
  expect([await band.boundingBox(), await search.boundingBox()]).toEqual(before);
  // Opening a source moves nothing in the list; Escape gives the focus back to its row.
  const open = page.getByRole("button", { name: /^Open Single Audit Act/ });
  const row = await open.boundingBox();
  await open.click();
  const panel = page.getByRole("region", { name: /^Single Audit Act/ });
  await expect(panel.getByRole("region", { name: /^Sections/ }).getByRole("listitem").first()).toBeVisible();
  await expect(panel.getByRole("link", { name: /^Official page/ })).toBeVisible();
  expect(await open.boundingBox()).toEqual(row);
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await expect(open).toBeFocused();
  // Far down the list, a new search starts the results just under the search, which stayed in view.
  await page.getByRole("button", { name: "Clear" }).click();
  await page.locator(".lb-row", { hasText: "MAAPP, Section 9: Travel" }).scrollIntoViewIfNeeded();
  await expect(search).toBeInViewport();
  await search.fill("POMS");
  await expect(page.getByRole("button", { name: /^Open SSA Program Operations Manual System \(POMS\), DI 23030/ })).toBeInViewport();
  // The limits at the foot.
  await page.getByRole("button", { name: "Clear" }).click();
  const limits = page.getByRole("region", { name: "Limits" });
  await limits.scrollIntoViewIfNeeded();
  await expect(limits).toContainText("Not held");
  await expect(limits).toContainText("Before relying on a citation");
});

test("at 150% zoom the Library stays usable", async ({ page }) => {
  await page.setViewportSize({ width: 853, height: 533 });
  await freshStart(page, { search: "?case=library" });
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Source library", exact: true }).click();
  await page.getByRole("searchbox", { name: "Find a source" }).fill("travel card");
  const open = page.getByRole("button", { name: /Travel Card$/ });
  await expect(open).toBeInViewport();
  await open.click();
  await expect(page.getByRole("region", { name: "MAAPP, 19.20.80 - Travel Card" }).getByRole("button", { name: "Close" })).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  // A section lies over the source's column, its close in reach.
  await freshStart(page);
  await page.goto("/#/library/34-cfr-361/361.47");
  const words = page.getByRole("region", { name: "34 CFR 361.47" });
  await expect(words.getByRole("button", { name: "Close the section" })).toBeInViewport();
  await expect(words.getByLabel("34 CFR 361.47, the stored words")).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});

test("the Library opens a source to its sections, and a section to its stored words beside them, from a click, its address, or the report", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  // Measured still: the panel's short slide in would move what is measured.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await freshStart(page);
  await sideMenu(page).getByRole("link", { name: "Source library", exact: true }).click();
  await page.getByRole("button", { name: /^Open 34 CFR Part 361/ }).click();
  await expect(page).toHaveURL(/#\/library\/34-cfr-361$/);
  const panel = page.getByRole("region", { name: "34 CFR Part 361" });
  const list = panel.getByRole("region", { name: "Sections 49" });
  await expect(list.getByRole("listitem")).toHaveCount(49);
  // Long, so it can be searched.
  await panel.getByRole("searchbox", { name: "Find a section of 34 CFR Part 361" }).fill("record");
  await expect(list.getByRole("listitem")).toHaveText([/^361\.47\s*Record of services$/, /^361\.56\s*Requirements for closing/]);
  const item = list.getByRole("link", { name: /^361\.47/ });
  const where = await item.boundingBox();
  const column = await panel.locator(".lb-col").boundingBox();
  await item.click();
  await expect(page).toHaveURL(/#\/library\/34-cfr-361\/361\.47$/);
  const words = panel.getByRole("region", { name: "34 CFR 361.47" });
  await expect(words.getByLabel("34 CFR 361.47, the stored words")).toContainText("record of services");
  // The list stays where it is; the words open to its left.
  expect(await item.boundingBox()).toEqual(where);
  expect(await panel.locator(".lb-col").boundingBox()).toEqual(column);
  expect((await words.boundingBox())!.x + (await words.boundingBox())!.width).toBeLessThanOrEqual(column!.x + 1);
  await page.keyboard.press("Escape");
  await expect(words).toBeHidden();
  await expect(item).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  // From its address.
  await page.goto("/#/library/ms-code-25-65/25-65-9");
  await expect(page.getByRole("region", { name: "Mississippi Code § 25-65-9" })).toContainText("Internal audit of directors and staff");
  // From a source card in the report.
  await openSampleDraft(page);
  await part(page, "7.6").locator(".txt").click();
  await part(page, "7.6").getByRole("button", { name: /^Citation \d+,/ }).first().click();
  const fromReport = overQuotes(page).getByRole("link", { name: "Open in Source library" });
  const target = await fromReport.getAttribute("href");
  expect(target).toMatch(/^#\/library\/[^/]+\/[^/]+$/);
  await fromReport.click();
  await expect(page.locator(".lb-read")).toBeVisible();
  await expect(page.locator(".lb-sec[aria-current='true']")).toBeVisible();
});

test("Procedures starts a procedure's draft in one click and shows it drafting", async ({ page }) => {
  await page.clock.install();
  await freshStart(page);
  await goProcedures(page);
  await page.getByRole("button", { name: "Draft Vendor payment review" }).click();
  await expect(page.locator("main .epigraph")).toHaveText("“Draft a procedure for reviewing payments to vendors”");
  // A draft just started is first in Recents.
  await page.getByRole("button", { name: "Open the menu" }).click();
  await expect(sideMenu(page).getByRole("group", { name: "Recents" }).getByRole("link").first()).toHaveText("Draft a procedure for reviewing payments to vendors");
  await goProcedures(page);
  await expect(page.getByText("Vendor payment review").locator("xpath=ancestor::li")).toContainText("Drafting");
});

test("a procedure keeps its finalized version on the board beside a newer draft, shows its history, and drafts a new version", async ({ page }) => {
  await freshStart(page);
  await goProcedures(page);
  const row = page.getByText("Annual risk assessment").locator("xpath=ancestor::li");
  await expect(row).toContainText("Finalized Nov 20, 2026");
  await expect(row).toContainText("Drafted · 21 open");
  await expect(row.getByRole("button", { name: /Draft/ })).toHaveCount(0);
  await row.getByRole("button", { name: "History of Annual risk assessment" }).click();
  const history = row.getByRole("region", { name: "History of Annual risk assessment" });
  await expect(history.getByRole("listitem")).toHaveText([/^Draft Nov 24, 2026Drafted · 21 open/, /^Finalized Nov 20, 2026Withdraw this versionCurrent version/, /^Draft Nov 17, 2026Archived/]);
  await history.getByRole("link", { name: "Open Finalized Nov 20, 2026, the current version" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Annual Internal Audit Risk Assessment" })).toBeVisible();
  await goProcedures(page);
  // The newer draft is finalized: it takes the place of the older version, and a new version can be drafted.
  await row.getByRole("link", { name: "Open the newer draft of Annual risk assessment" }).click();
  await page.getByRole("button", { name: "Finalize…" }).first().click();
  await page.getByRole("button", { name: /^Finalize with \d+ open items$/ }).click();
  await expect(page.getByText("Finalized by staff").first()).toBeVisible();
  await goProcedures(page);
  await expect(row.getByRole("link", { name: "Open the current version of Annual risk assessment" })).toHaveAttribute("href", "#/runs/sample-risk-redraft");
  await expect(row).not.toContainText("Drafted · 21 open");
  await row.getByRole("button", { name: "Draft a new version of Annual risk assessment" }).click();
  await expect(page.locator("main .epigraph")).toHaveText("“Draft a procedure for the annual internal audit risk assessment”");
  await goProcedures(page);
  await expect(row).toContainText("Draft in progress");
  await expect(row.getByRole("link", { name: "Open the newer draft of Annual risk assessment" })).toHaveAttribute("href", "#/runs/sample-run-1");
});

test("on Drafts a draft is archived from the row in focus, leaves the lists and the board, and comes back with Show archived", async ({ page }) => {
  await freshStart(page);
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Drafts", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Archive / })).toHaveCount(0);
  const open = page.getByRole("link", { name: /^Open Routine Case Review of OVR and OVRB Cases/ });
  await open.focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: /^Archive Routine Case Review of OVR and OVRB Cases/ })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("row", { name: /Routine Case Review of OVR and OVRB Cases/ })).toHaveCount(0);
  await expect(page.getByRole("status").filter({ hasText: "Archived Routine Case Review of OVR and OVRB Cases." })).toBeVisible();
  await expect(page.getByText("3 drafts", { exact: true })).toBeVisible();
  // The procedure's row on the board no longer shows it.
  await goProcedures(page);
  await expect(page.getByText("Routine case review").locator("xpath=ancestor::li")).toContainText("Not started");
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Drafts", exact: true }).click();
  await page.getByRole("switch", { name: "Show archived" }).click();
  const archived = page.getByRole("row", { name: /Routine Case Review of OVR and OVRB Cases/ });
  await expect(archived).toContainText("Archived");
  await archived.hover();
  await archived.getByRole("button", { name: /^Unarchive / }).click();
  await expect(archived).not.toContainText("Archived");
  // A procedure's current version is never offered for archiving; it can be withdrawn, after one plain question.
  const current = page.getByRole("row").filter({ hasText: "Current version" });
  await current.hover();
  await expect(current.getByRole("button")).toHaveText(["Withdraw this version"]);
  await current.getByRole("button", { name: /^Withdraw this version/ }).click();
  const confirm = page.getByRole("group", { name: /^Withdraw Annual Internal Audit Risk Assessment/ });
  await expect(confirm).toContainText("Nothing is deleted.");
  await confirm.getByRole("button", { name: "Withdraw" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Withdrew Annual Internal Audit Risk Assessment." })).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "Current version" })).toHaveCount(0);
  await goProcedures(page);
  await expect(page.getByText("Annual risk assessment").locator("xpath=ancestor::li")).not.toContainText("Finalized Nov 20, 2026");
});

test("a finished run replays on the stage and waits there for the report", async ({ page }) => {
  await page.clock.install();
  await freshStart(page);
  await openSampleDraft(page);
  await page.getByRole("link", { name: "Replay how it was made" }).click();
  const replay = page.getByRole("group", { name: "Replay", exact: true });
  await expect(page.locator(".run-show")).toBeVisible();
  await expect(page.getByText(/^Replay · .* · 1x$/)).toBeVisible();
  await replay.getByRole("button", { name: "4x" }).click();
  await page.clock.runFor(16_000);
  await expect(page.locator(".rs-sec.is-ready").first()).toBeVisible();
  await page.clock.runFor(10_000);
  await expect(page.getByRole("heading", { name: /^Ready/ })).toBeVisible();
  await page.clock.runFor(5_000);
  await expect(page).toHaveURL(/#\/runs\/sample-new-procedure\/replay$/);
  await page.getByRole("button", { name: "Open the report" }).click();
  await expect(reportSummary(page)).toBeVisible();
  await expect(page).toHaveURL(/#\/runs\/sample-new-procedure$/);
});

test("the report's made-in line leads back to the run drawn, and the report opens again from there", async ({ page }) => {
  await freshStart(page);
  await openSampleDraft(page);
  await page.getByRole("link", { name: /^Made in .*Show the run drawn\.$/ }).click();
  await expect(page).toHaveURL(/#\/runs\/sample-new-procedure\/made$/);
  await expect(page.getByRole("heading", { name: /^Ready/ })).toBeVisible();
  await expect(page.locator(".rs-sec.is-ready")).toHaveCount(12);
  await page.getByRole("button", { name: "Open the report" }).click();
  await expect(reportSummary(page)).toBeVisible();
  await expect(page).toHaveURL(/#\/runs\/sample-new-procedure$/);
});

test("a run that switched model at its daily limit names both models wherever it names one", async ({ page }) => {
  await page.clock.install();
  await freshStart(page, { search: "?case=switch" });
  await startRun(page);
  await page.clock.runFor(20_000);
  await expect(page.locator(".rs-top .rs-chip")).toHaveText("Professional · Model: Opus 4.6");
  await page.clock.runFor(16_000);
  await expect(page.locator(".rs-top .rs-chip")).toHaveText("Professional · Models: Opus 4.6, Sonnet 4.6");
  await waitForReady(page);
  await page.getByRole("button", { name: "Open the report" }).click();
  await expect(page.locator(".story-made")).toHaveText("Professional · Models: Opus 4.6, Sonnet 4.6");
});

test("a draft is made in the mode chosen and names its models in a few words; AWS models change the costs and the models", async ({ page }) => {
  await page.clock.install();
  await freshStart(page);
  // Closed, the menu names the mode; opened, each mode's cost and use.
  await expect(page.getByRole("button", { name: "Mode: Professional" })).toHaveText("Professional");
  const modes = await openModes(page);
  await expect(modes.getByRole("menuitemradio", { name: "Professional" })).toHaveAttribute("aria-checked", "true");
  await expect(modes).toHaveText(/^ModeProfessional7¢ · Everyday useExpert53¢ · Complex procedures$/);
  await modes.getByRole("menuitemradio", { name: "Expert" }).click();
  await startRun(page);
  await expect(page.locator(".rs-top .rs-chip")).toHaveText("Expert · Models: Sonnet 5.5, Haiku 5.5");
  await waitForReady(page);
  await page.getByRole("button", { name: "Open the report" }).click();
  await expect(page.locator(".story-made")).toHaveText("Expert · Models: Sonnet 5.5, Haiku 5.5");
  // Nothing says where the models ran, and there are no details to open.
  await expect(page.locator("body")).not.toContainText("OpenRouter");
  await expect(page.locator("body")).not.toContainText("AWS");
  await expect(page.getByRole("button", { name: "Details" })).toHaveCount(0);
  // Switched to the AWS models, at once: the picker gives their costs, and the chosen mode is kept.
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("switch", { name: "AWS models", checked: false }).click();
  await expect(page.getByRole("switch", { name: "AWS models", checked: true })).toBeVisible();
  await goHome(page);
  await openModes(page);
  await expect(modes).toHaveText(/^ModeProfessional74¢ · Everyday useExpert\$1\.40 · Complex procedures$/);
  await expect(modes.getByRole("menuitemradio", { name: "Expert" })).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Escape");
  // The Procedures page's one click drafts in the same mode, named at its top.
  await goProcedures(page);
  await expect(page.getByRole("button", { name: "Mode: Expert" })).toHaveText("ModeExpert");
  await page.getByRole("button", { name: "Draft Vendor payment review" }).click();
  await expect(page.locator(".rs-top .rs-chip")).toHaveText("Expert · Models: Opus 4.6, Sonnet 4.6");
});

test("a draft that stops for want of credit gives the server's reason, a link to Settings, and tries again on the AWS models", async ({ page }) => {
  await page.clock.install();
  await freshStart(page, { search: "?case=credit" });
  await startRun(page);
  await page.clock.runFor(50_000);
  const card = page.getByRole("alert").filter({ hasText: "Stopped" });
  await expect(card).toContainText("OpenRouter credit has run out. Switch models in Settings.");
  await expect(card.getByText(/^Saved/)).toHaveCount(0);
  await expect(card.getByRole("heading", { name: /^Stopped/ })).toBeVisible();
  await expect(page.locator(".rs-track")).toContainText("stopped at 0:47");
  await card.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("switch", { name: "AWS models" }).click();
  await expect(page.getByRole("switch", { name: "AWS models", checked: true })).toBeVisible();
  await page.goBack();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".rs-top .rs-chip")).toHaveText("Professional · Models: Sonnet 4.6, Haiku 4.5");
  await waitForReady(page);
  await expect(page.getByRole("heading", { name: /^Ready/ })).toBeVisible();
});

test("a failed run says why and can be tried again", async ({ page }) => {
  await freshStart(page);
  await openFailedDraft(page);
  await expect(page.getByRole("heading", { name: /^Stopped/ })).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: "Stopped" })).toContainText("This draft stopped making progress and was closed.");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator("main .epigraph")).toHaveText(`“${REQUEST}”`);
});

test("in the classic report the keyboard alone reviews a draft: J and K, the command menu, deciding", async ({ page }) => {
  await freshStart(page, { classic: true });
  await openSampleDraft(page);
  await page.keyboard.press("j");
  await expect(block(page, "1.p1")).toHaveClass(/is-sel/);
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByRole("combobox").fill("proced");
  await page.keyboard.press("Enter");
  await expect(page.locator("#sec-7 .sec-h")).toBeFocused();
  await page.keyboard.press("o");
  await expect(lightTable(page).getByRole("region", { name: /Decide/ })).toContainText("1 of 21");
  await page.keyboard.press("r");
  await expect(lightTable(page).getByRole("region", { name: /Decide/ })).toContainText("2 of 21");
  await page.keyboard.press("Escape");
  await expect(lightTable(page).getByRole("heading", { name: "Before you rely on it" })).toBeVisible();
});

test("in the classic report on a projector (1280 by 720) the step being decided and its card are both in view", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await freshStart(page, { classic: true });
  await openSampleDraft(page);
  await page.getByRole("button", { name: /Decide items/ }).click();
  const decide = lightTable(page).getByRole("region", { name: /Decide/ });
  await expect(decide.getByRole("button", { name: "Mark resolved" })).toBeInViewport();
  await expect(block(page, "7.6")).toBeInViewport();
});

test("in the classic report at 150% zoom the light table sits under the document and both stay usable", async ({ page }) => {
  await page.setViewportSize({ width: 853, height: 533 });
  await freshStart(page, { classic: true });
  await openSampleDraft(page);
  await page.getByRole("button", { name: /Decide items/ }).click();
  await expect(block(page, "7.6")).toBeInViewport();
  await page.waitForTimeout(600);
  const table = (await page.locator(".light").boundingBox())!;
  const step = (await block(page, "7.6").boundingBox())!;
  expect(table.y).toBeGreaterThan(533 * 0.4);
  expect(step.y + 20).toBeLessThan(table.y);
  await expect(lightTable(page).getByRole("region", { name: /Decide/ })).toBeVisible();
});

test("in the report, a staff member checks the quotes beside each part, decides, edits, finalizes and downloads Word", async ({ page }) => {
  await page.clock.install();
  await freshStart(page);
  await startRun(page);
  await waitForDraft(page);
  const summary = page.getByRole("group", { name: "Before you rely on it" });
  await expect(summary).toContainText("Quoted passages 30");
  await expect(page.locator(".story-made")).toHaveText("Professional · Model: Haiku 5.5");
  // A found quote: its chip opens the source over the quotes column, the words lit, and nothing moves.
  await page.evaluate(() => {
    const box = document.querySelector(".qb-stage")!;
    const el = document.getElementById("block-7.4")!;
    box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - 20;
  });
  // Let the sources' details arrive (their status words), then measure.
  await page.waitForTimeout(600);
  const before = await part(page, "7.6").boundingBox();
  const chip = part(page, "7.6").getByRole("button", { name: /^Citation 7, 34 CFR 361\.45\(e\),/ }).first();
  await chip.click();
  await expect(overQuotes(page)).toContainText("Found word for word");
  await expect(overQuotes(page).locator("mark.lit")).toContainText("individualized plan for employment");
  expect((await part(page, "7.6").boundingBox())!.y).toBeCloseTo(before!.y, 0);
  await page.keyboard.press("Escape");
  await expect(overQuotes(page)).toBeHidden();
  await expect(chip).toBeFocused();
  // A quote that needs review: the draft's words beside the closest in the source.
  await part(page, "7.6").getByRole("button", { name: /^Citation 27,/ }).first().click();
  await expect(overQuotes(page)).toContainText("Quote not in this section");
  await expect(overQuotes(page).locator("mark.near")).toBeVisible();
  // Deciding from the To do tab, with a note.
  await page.getByRole("tab", { name: /To do/ }).click();
  await page.getByRole("tabpanel").getByRole("button").first().click();
  await expect(overQuotes(page)).toContainText("1 of 21");
  await overQuotes(page).getByLabel(/Note, optional/).fill("Checked the quote against § 361.45 myself.");
  await overQuotes(page).getByRole("button", { name: /Mark resolved/ }).click();
  await expect(overQuotes(page)).toContainText("Resolved");
  await expect(page.getByRole("button", { name: /Decide items/ })).toContainText("20");
  await expect(page.locator(".left-h")).toContainText("1 of 21 decided");
  await page.keyboard.press("n");
  await expect(overQuotes(page)).toContainText("2 of 21");
  // Editing in place; the save and the server's re-check.
  await part(page, "7.2").locator(".txt").click();
  await page.keyboard.press("e");
  await page.keyboard.press("End");
  await page.keyboard.type(" The District Manager is told one week before the review starts.");
  await page.keyboard.press("Enter");
  await expect(part(page, "7.2").getByText("Edited by staff")).toBeVisible();
  await page.clock.runFor(1500);
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  // Finalize, then the draft is locked.
  await page.getByRole("button", { name: "Finalize…" }).click();
  const dialog = overQuotes(page).getByRole("dialog", { name: "Finalize this procedure?" });
  await expect(dialog).toContainText("20 items are still open");
  await expect(dialog).toContainText("TraceBright will remember 1 of your edits");
  await dialog.getByRole("button", { name: "Finalize with 20 open items" }).click();
  await expect(overQuotes(page).getByRole("heading", { name: "Finalized by staff" })).toBeVisible();
  await part(page, "7.2").locator(".txt").click();
  await expect(part(page, "7.2").getByRole("button", { name: /^Edit/ })).toHaveCount(0);
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download Word" }).first().click();
  expect((await downloading).suggestedFilename()).toBe("Routine Case Review of OVR and OVRB Cases.doc");
});

test("in the report the keyboard alone moves, opens sources, steps through citations and decides", async ({ page }) => {
  await freshStart(page);
  await openSampleDraft(page);
  await page.keyboard.press("j");
  await expect(part(page, "1.p1")).toBeFocused();
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByRole("combobox").fill("proced");
  await page.keyboard.press("Enter");
  await expect(page.locator("#sec-7")).toBeFocused();
  await page.keyboard.press("j");
  // From the section's heading, J goes to the section's first part.
  expect(await page.evaluate(() => (document.activeElement as HTMLElement).dataset.block?.startsWith("7."))).toBe(true);
  await part(page, "7.6").locator(".txt").click();
  await expect(part(page, "7.6")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(overQuotes(page)).toContainText("6 of 6");
  await page.keyboard.press("]");
  await expect(overQuotes(page)).toContainText("1 of 6");
  await page.keyboard.press("n");
  await expect(overQuotes(page)).toContainText("1 of 21");
  await page.keyboard.press("r");
  await expect(overQuotes(page)).toContainText("Resolved");
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "Keys" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Keys" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(overQuotes(page)).toBeHidden();
});

for (const size of [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
]) {
  test(`in the report at ${size.width} by ${size.height} nothing moves when a part takes focus, a source opens or closes, or a save returns`, async ({ page }) => {
    await page.setViewportSize(size);
    await freshStart(page);
    await openSampleDraft(page);
    await page.evaluate(() => {
      const box = document.querySelector(".qb-stage")!;
      const el = document.getElementById("block-7.4")!;
      box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - 20;
    });
    const ids = ["7.4", "7.5", "7.6", "7.7", "7.8"];
    const where = () => page.evaluate((list) => list.map((id) => Math.round(document.getElementById(`block-${id}`)!.getBoundingClientRect().top * 2) / 2), ids);
    const first = await where();
    await part(page, "7.6").locator(".txt").click();
    await expect(part(page, "7.6").getByRole("button", { name: "Decide" })).toBeVisible();
    expect(await where()).toEqual(first);
    await part(page, "7.6").getByRole("button", { name: /^Citation 27,/ }).first().click();
    await expect(overQuotes(page)).toBeVisible();
    expect(await where()).toEqual(first);
    // The source lies exactly over the quotes column.
    const column = (await page.locator(".colnames .cn-quotes").boundingBox())!;
    const over = (await overQuotes(page).boundingBox())!;
    expect(Math.abs(over.x - column.x)).toBeLessThan(1.5);
    expect(Math.abs(over.width - column.width)).toBeLessThan(1.5);
    await page.keyboard.press("Escape");
    await expect(overQuotes(page)).toBeHidden();
    expect(await where()).toEqual(first);
    // An edit, then its save comes back from the server's check: nothing moves when it returns.
    await part(page, "7.5").locator(".txt").dblclick();
    await page.keyboard.press("End");
    await page.keyboard.type(" Noted.");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Saving…", { exact: true })).toBeVisible();
    await page.waitForTimeout(300);
    const edited = await where();
    await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 5000 });
    await expect(part(page, "7.5").getByText("re-checked", { exact: true })).toBeVisible();
    expect(await where()).toEqual(edited);
  });
}

test("in the report at 150% zoom the quotes sit under each part and a source opens at the right, both usable", async ({ page }) => {
  await page.setViewportSize({ width: 853, height: 533 });
  await freshStart(page);
  await openSampleDraft(page);
  await page.getByRole("button", { name: /Decide items/ }).click();
  await expect(part(page, "7.6")).toBeInViewport();
  await expect(overQuotes(page).getByRole("button", { name: /Mark resolved/ })).toBeInViewport();
  const notes = (await part(page, "7.6").locator(".p-notes").boundingBox())!;
  const text = (await part(page, "7.6").locator(".p-text").boundingBox())!;
  expect(notes.y).toBeGreaterThan(text.y + text.height - 2);
  const scrolls = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(scrolls).toBe(false);
});
