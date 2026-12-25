// What changes next: the days after the date, with the paragraphs that change.
import { expect, open, slider, test } from "./shared.ts";

test("the days to come, with how many paragraphs change and in which Directions", async ({ page }) => {
  await open(page, "small");
  const days = page.locator(".days-ahead > li");
  await expect(days).toHaveCount(1);
  await expect(days.first().getByRole("heading").first()).toHaveText("1 April 2027");
  await expect(days.first()).toContainText("in 97 days");
  await expect(days.first()).toContainText("2 paragraphs change in 1 rule.");
  await expect(days.first()).toContainText("Of the rules held here, 1 begins.");
  await expect(days.first()).toContainText("RBI/2026-27/306 replaces paragraphs 26 and 27 and adds new text.");
  await expect(page.locator(".next-lead")).toHaveText(
    "After 25 December 2026, something we know of changes on 1 day. RBI may have announced more since 22 December 2026, when its site was read.");
});

test("it goes with the date, and a day in it can be shown above", async ({ page }) => {
  await open(page, "small", "#date=2025-11-27");
  const days = page.locator(".days-ahead > li");
  await expect(days.first().getByRole("heading").first()).toHaveText("28 November 2025");
  await expect(days.first()).toContainText("in 1 day");
  await days.first().getByRole("button", { name: "28 November 2025" }).click();
  await expect(page.locator("#day")).toHaveText("28 November 2025");
  await expect(page.locator("#day")).toBeInViewport();
  await expect(days.first().getByRole("heading").first()).toHaveText("1 January 2026");
  await slider(page).press("End");
  await expect(page.locator(".next-lead")).toContainText("Nothing that we know of changes after");
  await expect(days).toHaveCount(0);
});

test("later days and longer lists are there when asked for", async ({ page }) => {
  await open(page, "doubt", "#date=2000-01-01");
  const days = page.locator(".days-ahead > li");
  await expect(days).toHaveCount(4);
  await page.getByRole("button", { name: /^Show later days/ }).click();
  expect(await days.count()).toBeGreaterThan(8);
  await expect(days.nth(4).getByRole("button").first()).toBeFocused();
});
