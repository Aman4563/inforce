// What is not certain never looks like a rule in force: a sign of its own, and words.
import { expect, open, slider, test, tile } from "./shared.ts";

const LIT = "on";

test("an amendment that we hold no text for", async ({ page }) => {
  await open(page, "doubt", "#date=2026-04-26&rule=rbi:md:12961");
  const own = await tile(page, "doubt", "rbi:md:12961");
  await expect(own).toHaveAttribute("data-look", LIT);
  await slider(page).press("ArrowRight");
  await expect(own).toHaveAttribute("data-look", "doubt");
  await expect(own.locator("button")).toHaveAttribute("aria-label", /: In force, with an open question$/);
  await expect(page.locator(".rule-state")).toContainText("RBI/2026-27/17 changes Annex I from 27 April 2026. We don't hold that annex.");
});

test("an amendment of which the paragraphs could not be identified", async ({ page }) => {
  await open(page, "doubt", "#date=2003-03-28&rule=rbi:nt:1113");
  await slider(page).press("ArrowRight");
  await expect(page.locator(".rule-state")).toHaveAttribute("data-look", "doubt");
  await expect(page.locator(".rule-state")).toContainText("changes it from 29 March 2003, in paragraphs that we could not identify.");
  await expect(page.locator(".rule-state")).toContainText("may amend it. Which document it amends is not settled.");
});

test("a link that nobody has confirmed", async ({ page }) => {
  await open(page, "doubt", "#date=2025-11-27&rule=rbi:ref:RBI/2010-11/904");
  await expect(page.locator(".rule-state")).not.toContainText("may have replaced it");
  await slider(page).press("ArrowRight");
  await expect(page.locator(".rule-state")).toHaveAttribute("data-look", "unknown");
  await expect(page.locator(".rule-state")).toContainText(
    "RBI/DoR/2025-26/365 may have replaced it from 28 November 2025. Nobody has confirmed this link.");
  await expect(page.locator(".part", { hasText: "What replaced it" })).toContainText("Nothing that anyone has confirmed. What may have is named above.");
});

test("a number that RBI's documents give two dates", async ({ page }) => {
  await open(page, "doubt", "#date=2026-12-25&rule=rbi:ref:RBI/2010-11/901");
  await expect(page.locator(".rule-state")).toHaveAttribute("data-look", "unknown");
  await expect(page.locator(".rule-state strong")).toHaveText("Not known");
  await expect(page.locator(".rule-state")).toContainText("RBI's documents give this number two dates, so it may be two circulars.");
});

test("a circular that RBI withdrew only years later, with thousands of others", async ({ page }) => {
  await open(page, "small", "#date=2023-06-30&rule=rbi:nt:12407");
  const state = page.locator(".rule-state");
  const began = "It may not have begun yet: rules that we have read began up to 129 days after their issue. From 1 November 2023 on we take it as begun.";
  await expect(state).toHaveAttribute("data-look", "doubt");
  await expect(state).toContainText("Issued on 1 November 2022. We haven't read its page, so it may have begun later.");
  await expect(state).toContainText("It ends on 1 January 2026 at the latest, withdrawn by RBI/2025-26/100. " +
    "From 1 July 2023 on it is not sure that it still applied.");
  await expect(state.locator(".doubts li")).toHaveText([began]);
  // in the first year after its issue the open beginning is the headline, also once it may have lapsed
  const may = "Issued, may not have begun yet";
  await expect(state.locator("strong")).toHaveText(may);
  await expect(state.locator(".step")).toHaveText("Look up its own text at RBI: it should say from when it applies.");
  await slider(page).press("ArrowRight");
  await expect(state).toHaveAttribute("data-look", "doubt");
  await expect(state.locator("strong")).toHaveText(may);
  const late = "RBI withdrew it only on 1 January 2026, by RBI/2025-26/100 with thousands of others, and says that some of them had " +
    "become obsolete before. So it may not have applied any more on this date.";
  await expect(state.locator(".doubts li")).toHaveText([began, late]);
  await expect(state).not.toContainText("It ends on");
  await page.evaluate(() => (location.hash = "#date=2023-11-01&rule=rbi:nt:12407"));
  await expect(state.locator(".doubts li")).toHaveText([late]);
  await expect(state.locator("strong")).toHaveText("Not withdrawn yet, may have lapsed");
  await expect(state.locator(".step")).toHaveText("Look for newer Directions on the subject from before this date. If none is here, ask RBI.");
  // in the search too, though the circular is known by its number only
  await page.getByRole("searchbox").fill(await page.locator("#rule-name").innerText());
  await expect(page.locator(".found button").first()).toContainText("Not withdrawn yet, may have lapsed");
  await state.getByRole("button", { name: "RBI/2025-26/100" }).click();
  await expect(page.locator("#rule-name")).toContainText("Withdrawal of circulars");
});

test("a withdrawal without a day", async ({ page }) => {
  await open(page, "small", "#date=2026-12-21&rule=rbi:nt:12711");
  const state = page.locator(".rule-state");
  await expect(state).toHaveAttribute("data-look", "unknown");
  await expect(state).toContainText(/gives no day\. That was so by 22 December 2026, and may have been earlier\./);
  await slider(page).press("ArrowRight");
  await expect(state).toHaveAttribute("data-look", "off");
  await expect(state).toContainText("names it and gives no day. That was so by 22 December 2026, and may have been earlier.");
});

test("an end for some firms only, of a rule on a list without a day", async ({ page }) => {
  await open(page, "doubt", "#date=2025-11-27&rule=rbi:nt:99907");
  const state = page.locator(".rule-state");
  await expect(state).toHaveAttribute("data-look", "unknown");
  await expect(state.locator("strong")).toHaveText("Not known");
  await expect(state).toContainText("For NBFCs it ends only on 28 November 2025, repealed by RBI/DoR/2025-26/365.");
  await expect(state).toContainText("A language model read that this is one of them, and nobody has confirmed that yet.");
  await slider(page).press("ArrowRight");
  await expect(state).toHaveAttribute("data-look", "unknown");
  await expect(state.locator("strong")).toHaveText("Ended for NBFCs, not known for others");
  await expect(state).toContainText("For NBFCs it ended on 28 November 2025, repealed by RBI/DoR/2025-26/365.");
  const after = page.locator(".part", { hasText: "What replaced it" });
  await expect(after).toContainText("repealed it for NBFCs from 28 November 2025");
  await after.getByRole("button").click();
  const before = page.locator(".part", { hasText: "What it replaced" });
  await before.getByRole("button", { name: /^Show \d+ more$/ }).click();
  await expect(before).toContainText("repealed for NBFCs from 28 November 2025");
});

test("an earlier edition of a yearly text", async ({ page }) => {
  await open(page, "doubt", "#date=2010-07-03&rule=rbi:ref:RBI/2010-11/902");
  const state = page.locator(".rule-state");
  await expect(state).toHaveAttribute("data-look", "doubt"); // in the first year of one that we know by its number
  await slider(page).press("ArrowRight");
  await expect(state).toHaveAttribute("data-look", "edition");
  await expect(state.locator("strong")).toHaveText("Earlier edition, may have lapsed");
  await expect(state.locator("use")).toHaveAttribute("href", "#sign-edition");
  await expect(state).toContainText("A later edition exists: RBI/2010-11/904. RBI doesn't say when this one stopped applying.");
  await expect(state.locator(".step")).toHaveCount(0); // the card names what to read
  // which is no successor: what stands there is what RBI says ended it
  await expect(page.locator(".part", { hasText: "What replaced it" })).toContainText("RBI/DoR/2025-26/365 repealed it from 1 June 2026");
  await state.getByRole("button", { name: "RBI/2010-11/904" }).click();
  await expect(page.locator("#rule-name")).toHaveText("RBI/2010-11/904");
});

test("a rule of which only a part has to wait has no open question", async ({ page }) => {
  await open(page, "doubt", "#date=2025-12-31&rule=rbi:md:12942");
  const state = page.locator(".rule-state");
  await expect(state).toHaveAttribute("data-look", "doubt");
  await expect(state.locator("strong")).toHaveText("In force, not yet for all or in full");
  await expect(state.locator(".doubts li").first()).toHaveText("Not all of it yet: one part from 1 January 2026.");
  await expect(state.locator(".step")).toHaveCount(0);
});

test("paragraphs changed since the wording that RBI shows", async ({ page }) => {
  await open(page, "doubt", "#date=2026-12-31&rule=rbi:md:12942");
  await expect(page.locator(".rule-state")).toHaveAttribute("data-look", LIT);
  await slider(page).press("ArrowRight");
  await expect(page.locator(".rule-state")).toHaveAttribute("data-look", "part");
  await expect(page.locator(".rule-state")).toContainText(/From 1 January 2027, RBI\/2026-27\/123 .*paragraphs? /);
});

test("without RBI's lists the page has no day of reading and no big change, and says neither", async ({ page }) => {
  await open(page, "doubt");
  await expect(page.locator("#as-of")).toHaveText("");
  await expect(page.locator(".story")).toHaveCount(0);
  await expect(page.locator("#days button")).toHaveCount(2);
  await expect(page.locator("body")).not.toContainText(/null|undefined|NaN/);
});
