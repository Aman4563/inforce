// From the smallest phone to a wide screen, and at 200% zoom, everything fits and can be hit.
import { expect, open, slider, test } from "./shared.ts";

const SIZES = [[320, 640], [390, 844], [768, 1024], [1024, 768], [1440, 900], [1920, 1080]] as const;

for (const [width, height] of SIZES) {
  test(`nothing is cut off or pushed out at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    for (const hash of ["", "#date=2025-11-28&rule=rbi:nt:12848"]) {
      await page.goto("about:blank");
      await open(page, "small", hash);
      for (const summary of await page.locator("summary").all()) await summary.click();
      await page.getByRole("searchbox").fill("directions");
      const out = await page.evaluate(() => {
        const wide = document.documentElement.clientWidth;
        const bad: string[] = [];
        const name = (e: Element) => `${e.tagName}.${e.className} ${e.textContent!.slice(0, 40)}`;
        if (document.documentElement.scrollWidth > wide) bad.push(`the page is ${document.documentElement.scrollWidth} wide`);
        for (const e of document.querySelectorAll<HTMLElement>("body *:not(svg *, .hidden, .hidden *, .skip, .signs, .scroll *)")) {
          const { left, right, width: w, height: h } = e.getBoundingClientRect();
          if (w === 0 || h === 0) continue;
          if (left < -1 || right > wide + 1) bad.push(`outside: ${name(e)}`);
          const cut = getComputedStyle(e);
          if (cut.overflowX !== "visible" && cut.textOverflow !== "ellipsis" && !e.matches(".scroll, input") && e.scrollWidth > e.clientWidth + 1) bad.push(`cut: ${name(e)}`);
        }
        return bad;
      });
      expect(out).toEqual([]);
    }
  });
}

test("at 200% zoom on a laptop all is there", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 640, height: 430 }, deviceScaleFactor: 2, reducedMotion: "reduce" });
  const page = await context.newPage();
  await open(page, "small");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await slider(page).press("Home");
  await expect(page.locator("#day")).toHaveText("4 January 2019");
  await context.close();
});

test("with larger letters nothing runs into another", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "small");
  await page.evaluate(() => {
    for (const e of document.querySelectorAll<HTMLElement>("p, li, h1, h2, h3, h4, button, label, summary")) {
      e.style.lineHeight = "1.5";
      e.style.letterSpacing = "0.12em";
      e.style.wordSpacing = "0.16em";
    }
  });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("what can be pressed is large enough, or has room around it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "small", "#date=2025-11-28");
  const small = await page.evaluate(() => {
    // WCAG 2.2, 2.5.8: 24 by 24, or a circle of 24 around its middle that touches no other; links in text aside
    const all = [...document.querySelectorAll<HTMLElement>("button:not(.to-rule), summary, input, .handle, nav a")].filter((e) => e.checkVisibility());
    const box = (e: HTMLElement) => (e.matches(".handle") ? e.querySelector(".grip")! : e).getBoundingClientRect();
    const mid = all.map((e) => { const b = box(e); return [b.x + b.width / 2, b.y + b.height / 2, b.width, b.height] as const; });
    return all.filter((_, i) => {
      const [x, y, w, h] = mid[i]!;
      if (w >= 24 && h >= 24) return false;
      return mid.some(([x2, y2], j) => j !== i && Math.hypot(x - x2, y - y2) < 24);
    }).map((e) => e.outerHTML.slice(0, 90));
  });
  expect(small).toEqual([]);
});
