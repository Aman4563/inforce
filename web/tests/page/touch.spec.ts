// A finger drags the line sideways, and scrolls the page when it goes up or down.
import type { CDPSession, Page } from "@playwright/test";
import { day, expect, open, test } from "./shared.ts";

async function plot(page: Page) {
  await page.locator(".plot").scrollIntoViewIfNeeded();
  return (await page.locator(".plot").boundingBox())!;
}

async function swipe(cdp: CDPSession, from: [number, number], to: [number, number]): Promise<void> {
  const at = ([x, y]: [number, number]) => [{ x, y }];
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: at(from) });
  for (let i = 1; i <= 12; i++) {
    const p: [number, number] = [from[0] + ((to[0] - from[0]) * i) / 12, from[1] + ((to[1] - from[1]) * i) / 12];
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: at(p) });
    await new Promise((r) => setTimeout(r, 16));
  }
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
}

test("a tap on the chart moves the line there", async ({ page }) => {
  await open(page, "small");
  const box = await plot(page);
  await page.touchscreen.tap(box.x + 6, box.y + box.height / 2);
  await expect(day(page)).toHaveText(/ 2019$/);
});

test("a swipe sideways drags it", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "only Chromium takes the touches of a test");
  await open(page, "small");
  const box = await plot(page);
  const handle = (await page.locator(".handle").boundingBox())!;
  const top = await page.evaluate(() => scrollY);
  const cdp = await page.context().newCDPSession(page);
  const y = box.y + box.height / 2;
  await swipe(cdp, [handle.x, y], [box.x + box.width * 0.36, y]);
  await expect(day(page)).toHaveText(/ 2025$/);
  expect(await page.evaluate(() => scrollY)).toBe(top);
});

test("a swipe up scrolls the page and leaves the date alone", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "only Chromium takes the touches of a test");
  await open(page, "small");
  const box = await plot(page);
  const top = await page.evaluate(() => scrollY);
  const cdp = await page.context().newCDPSession(page);
  const x = box.x + box.width * 0.2;
  await swipe(cdp, [x, box.y + box.height * 0.8], [x + 3, box.y - 60]);
  await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(top + 60);
  await expect(day(page)).toHaveText("25 December 2026");
});

test("the line stays in reach over the tiles", async ({ page }) => {
  await open(page, "small");
  await page.locator(".board .as-table").scrollIntoViewIfNeeded();
  await page.evaluate(() => document.querySelector(".tiles")!.scrollIntoView({ block: "end" }));
  await expect(page.locator(".handle")).toBeInViewport();
  await expect(page.locator(".flag .flag-day")).toHaveText("25 Dec 2026");
});

test("a tile opens its rule", async ({ page }) => {
  await open(page, "small");
  await page.locator(".tiles button").nth(1).tap();
  await expect(page.locator("#rule-name")).toBeInViewport();
  await expect(page.locator("#rule-name")).toBeFocused();
});
