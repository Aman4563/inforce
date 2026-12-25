// A rule is found while someone types, by its number, its date, words of its title, or its subject.
import type { Page } from "@playwright/test";
import { expect, open, test } from "./shared.ts";

const found = (page: Page) => page.locator(".found button");
const said = (page: Page) => page.locator("#query-said");

test("by its number, whole or in part, however it is written", async ({ page }) => {
  await open(page, "small");
  const field = page.getByRole("searchbox");
  for (const text of ["RBI/2026-27/306", "2026-27/306", "rbi 2026 27 306", "DOR.STR.REC.258"]) {
    await field.fill(text);
    await expect(found(page).first(), text).toContainText("Securitisation Transactions Amendment Directions, 2026");
  }
});

test("at once, with each letter", async ({ page }) => {
  await open(page, "small");
  await page.getByRole("searchbox").pressSequentially("secur");
  await expect(said(page)).toHaveText("2 rules found.");
  await expect(found(page)).toHaveCount(2);
  await page.keyboard.press("Backspace");
  await page.getByRole("searchbox").fill("");
  await expect(said(page)).toHaveText(/^Changing next, after 25 December 2026:$/);
});

test("one that is not held, by its number or date", async ({ page }) => {
  await open(page, "small");
  for (const text of ["DoR.AUT.REC.81", "1 November 2022", "01/11/2022"]) {
    await page.getByRole("searchbox").fill(text);
    await expect(found(page), text).toHaveCount(1);
    await expect(found(page).first()).toContainText("DoR.AUT.REC.81/24.01.001/2022-23");
    await expect(found(page).first()).toContainText("known by number only");
  }
  await found(page).first().click();
  await expect(page.locator("#rule-name")).toHaveText("DoR.AUT.REC.81/24.01.001/2022-23");
  await expect(page.locator(".rule-state")).toContainText("Withdrawn from 1 January 2026 at the latest, by RBI/2025-26/100.");
  await expect(page.locator(".rule")).toContainText("Its own page is not in here.");
  await expect(page.getByRole("button", { name: "Copy address" })).toHaveCount(0);
});

test("each one found shows how it stands on the date", async ({ page }) => {
  await open(page, "small", "#date=2025-11-27");
  await page.getByRole("searchbox").fill("digital lending");
  await expect(found(page).first()).toContainText("In force");
  await page.getByRole("button", { name: /withdrawn/ }).click();
  await expect(found(page).first()).toContainText("Withdrawn");
  await expect(page.getByRole("searchbox")).toHaveValue("digital lending");
});

test("of those found by their titles, what is in force on the date comes first", async ({ page }) => {
  await open(page, "small", "#date=2025-11-27");
  await page.getByRole("searchbox").fill("directions");
  const looks = () => found(page).locator(".sign").evaluateAll((all) => all.map((s) => (s as HTMLElement).dataset.look));
  const lit = (all: (string | undefined)[]) => all.map((l) => ["on", "part", "doubt"].includes(l!));
  const before = await looks();
  expect(lit(before)).toEqual([...lit(before)].sort((a, b) => Number(b) - Number(a)));
  expect(new Set(lit(before)).size).toBe(2);
  await expect(found(page).first()).toContainText("Digital Lending Directions, 2025");
  await page.getByRole("button", { name: /^Today/ }).click();
  await expect(found(page).first()).not.toContainText("Digital Lending Directions, 2025");
  const after = await looks();
  expect(lit(after)).toEqual([...lit(after)].sort((a, b) => Number(b) - Number(a)));
});

test("above rules that all came after the date stands when RBI issued them, and what that means for the date", async ({ page }) => {
  await open(page, "small", "#date=2023-09-15");
  await page.getByRole("searchbox").fill("28 November 2025");
  await expect(said(page)).toHaveText(
    "4 rules found. RBI issued these only on 28 November 2025, so none of them applied on 15 September 2023. " +
      "They show what came later on a subject, not what held then.");
  for (const text of await found(page).allInnerTexts()) expect(text).toContain("Not yet in force");
  await page.getByRole("button", { name: /withdrawn/ }).click(); // to that day
  await expect(said(page)).toHaveText("4 rules found.");
});

test("it doesn't say so if a rule further down the list, not shown yet, was issued before the date", async ({ page }) => {
  await open(page, "doubt", "#date=2014-01-01");
  await page.getByRole("searchbox").fill("nbfc");
  await expect(found(page)).toHaveCount(12);
  for (const text of await found(page).allInnerTexts()) expect(text).toContain("Not yet in force");
  await expect(said(page)).toHaveText("21 rules found. The first 12:");
});

const SCOPE = "By subject a search finds only rules that were in force on 22 December 2026 or issued since 2025: 3 of those held here.";

test("by its subject, with the word that fits, and below those found by their title", async ({ page }) => {
  await open(page, "small");
  await page.getByRole("searchbox").fill("gold");
  await expect(said(page)).toHaveText(`1 rule found by its subject. ${SCOPE}`);
  await expect(found(page).first()).toContainText("Credit Facilities Directions, 2025");
  await expect(found(page).first()).toContainText("Subject: lending against gold");
  await page.getByRole("searchbox").fill("digital lending");
  await expect(said(page)).toHaveText(`2 rules found, 1 of them by its subject. ${SCOPE}`);
  await expect(found(page).first()).toContainText("Digital Lending Directions, 2025");
  await expect(found(page).first()).not.toContainText("Subject:");
  await expect(found(page).nth(1)).toContainText("Subject: digital lending");
  await page.getByRole("searchbox").fill("credit facilities");
  await expect(said(page)).toHaveText("1 rule found.");
});

test("by its subject on a date before it was issued", async ({ page }) => {
  await open(page, "small", "#date=2023-09-15");
  await page.getByRole("searchbox").fill("gold");
  await expect(said(page)).toHaveText(
    "1 rule found by its subject. RBI issued it only on 28 November 2025, so it did not apply on 15 September 2023. " +
      `It shows what came later on a subject, not what held then. ${SCOPE}`);
});

test("a longer question finds a rule whose subject stands in it, and says that the rest does not fit", async ({ page }) => {
  await open(page, "small");
  await page.getByRole("searchbox").fill("silver collateral of a farmer");
  await expect(said(page)).toHaveText(
    `Nothing here has all of that. 1 rule has a part of it as its subject. ${SCOPE} Look through the 3 Directions of 28 November 2025 held here.`);
  await expect(found(page).first()).toContainText("Subject: silver collateral");
  await said(page).getByRole("button", { name: "the 3 Directions of 28 November 2025" }).click();
  await expect(found(page)).toHaveCount(3);
});

test("nothing found is not the same as nothing in force, and the newest lists are offered", async ({ page }) => {
  await open(page, "small");
  await page.getByRole("searchbox").fill("RBI/1999-00/9999");
  await expect(said(page)).toHaveText(
    "Nothing to show has that number, date, title or subject. Look through the 3 Directions of 28 November 2025 held here. " +
      "The circular may still exist. Circulars in force that are not Master Directions are not in here. Nor are RBI's rules " +
      "for banks, and 2 withdrawn circulars are only counted in the chart.");
  await expect(found(page)).toHaveCount(0);
  await said(page).getByRole("button", { name: "the 3 Directions of 28 November 2025" }).click();
  await expect(page.getByRole("searchbox")).toHaveValue("28 November 2025");
  await expect(found(page)).toHaveCount(3);
});

test("with the keys alone", async ({ page }) => {
  await open(page, "small");
  await page.getByRole("searchbox").fill("directions");
  await page.keyboard.press("ArrowDown");
  await expect(found(page).first()).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(found(page).nth(1)).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await expect(page.getByRole("searchbox")).toBeFocused();
  await page.getByRole("searchbox").fill("RBI/2025-26/36");
  await page.keyboard.press("Enter");
  await expect(page.locator("#rule-name")).toHaveText("Digital Lending Directions, 2025");
  await expect(page.locator("#rule-name")).toBeFocused();
});

test("the examples to try find something", async ({ page }) => {
  await open(page, "small");
  const tries = page.locator(".try");
  expect(await tries.count()).toBe(3);
  for (let i = 0; i < 3; i++) {
    await tries.nth(i).click();
    await expect(page.getByRole("searchbox")).toHaveValue((await tries.nth(i).textContent())!);
    expect(await found(page).count()).toBeGreaterThan(0);
  }
});
