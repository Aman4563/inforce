// The first look moves once, for three seconds at most, and stops at a touch or key.
import type { Page } from "@playwright/test";
import { address } from "./sites.ts";
import { day, expect, open, slider, test } from "./shared.ts";

const LAST = "25 December 2026";

/** Writes down every date the page shows, and when, from its first drawing on. */
async function watch(page: Page): Promise<() => Promise<{ at: number; day: string }[]>> {
  await page.addInitScript(() => {
    const seen: { at: number; day: string }[] = [];
    (window as any).seen = seen;
    document.addEventListener("DOMContentLoaded", () => {
      const el = document.getElementById("day")!;
      new MutationObserver(() => seen.push({ at: performance.now(), day: el.textContent! })).observe(el, { childList: true, characterData: true, subtree: true });
    });
  });
  return () => page.evaluate(() => (window as any).seen);
}

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  test("it goes over the big change to today, once, in three seconds at most", async ({ page }) => {
    const seen = await watch(page);
    await open(page, "small");
    await expect(day(page)).not.toHaveText(LAST);
    await expect(day(page)).toHaveText(LAST, { timeout: 6000 });
    await page.waitForTimeout(600);
    const all = await seen();
    expect(all.at(-1)!.day).toBe(LAST);
    expect(all.at(-1)!.at - all[0]!.at).toBeLessThan(3000);
    const years = all.map((s) => new Date(s.day).getTime());
    expect(years[1]).toBeLessThan(new Date("28 November 2025").getTime());
    // the first is the date it was built with; then it only goes forward
    for (let i = 2; i < years.length; i++) expect(years[i]!).toBeGreaterThanOrEqual(years[i - 1]!);
    const length = all.length;
    await page.waitForTimeout(700);
    expect((await seen()).length).toBe(length);
    expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
    // and not again in this visit
    await page.reload();
    await expect(day(page)).toHaveText(LAST);
    await page.waitForTimeout(700);
    expect((await seen()).every((s) => s.day === LAST)).toBe(true);
  });

  for (const [what, stop] of [
    ["a key", (page: Page) => page.keyboard.press("Tab")],
    ["the mouse", (page: Page) => page.mouse.click(5, 5)],
    ["the wheel", (page: Page) => page.mouse.wheel(0, 10)],
  ] as const) {
    test(`${what} ends it at today`, async ({ page }) => {
      await open(page, "small");
      await expect(day(page)).not.toHaveText(LAST);
      await stop(page);
      await expect(day(page)).toHaveText(LAST, { timeout: 500 });
      await page.waitForTimeout(500);
      await expect(day(page)).toHaveText(LAST);
    });
  }

  test("whoever takes the line in between has it", async ({ page }) => {
    await open(page, "small");
    await expect(day(page)).not.toHaveText(LAST);
    await slider(page).press("Home");
    await expect(day(page)).toHaveText("4 January 2019");
    await page.waitForTimeout(500);
    await expect(day(page)).toHaveText("4 January 2019");
  });

  test("an address with a date shows that date, and stands still", async ({ page }) => {
    const seen = await watch(page);
    await open(page, "small", "#date=2025-11-27");
    await page.waitForTimeout(700);
    expect((await seen()).every((s) => s.day === "27 November 2025")).toBe(true);
  });
});

test("whoever asks for less motion gets none", async ({ page }) => {
  const seen = await watch(page);
  await page.goto(address("small"));
  await expect(day(page)).toHaveText(LAST);
  await page.waitForTimeout(700);
  expect((await seen()).every((s) => s.day === LAST)).toBe(true);
  await page.getByRole("button", { name: /withdrawn/ }).click();
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});
