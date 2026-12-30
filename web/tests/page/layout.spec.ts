// From the smallest phone to a wide screen, and at 200% zoom, everything fits and can be hit.
import { cut, daysOf, expect, open, places, slider, test } from "./shared.ts";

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

for (const [width, height] of SIZES) {
  test(`nothing moves out from under the pointer while the date changes at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    for (const site of ["small", "doubt"] as const) {
      await open(page, site);
      expect(await places(page, await daysOf(site))).toHaveLength(1);
    }
  });
}

for (const [width, height] of SIZES) {
  test(`the numbers at the line of the date lie above it, and above those of the axis, at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await open(page, "small");
    await slider(page).press("Home"); // so that they stand right over the axis's own
    const { foot, below } = await page.evaluate(() => {
      const letters = (e: Element) => { // without the room around them, of which each browser gives a text another amount
        const words = document.createRange();
        words.selectNodeContents(e);
        return [...words.getClientRects()];
      };
      return {
        foot: Math.max(...letters(document.querySelector(".flag")!).map((r) => r.bottom)),
        below: [document.querySelector(".handle")!.getBoundingClientRect().top,
          ...[...document.querySelectorAll(".plot .tick")].flatMap(letters).map((r) => r.top)],
      };
    });
    expect(below.length).toBeGreaterThan(1);
    expect(Math.min(...below)).toBeGreaterThanOrEqual(foot);
  });
}

test("in the key of the tiles the words stand still, whatever their number is", async ({ page }) => {
  await open(page, "small");
  const [none, many] = await page.evaluate(() => [0, 999].map((n) =>
    [...document.querySelectorAll(".looks strong")].map((e) => {
      e.textContent = String(n);
      const words = document.createRange();
      words.selectNodeContents(e.nextElementSibling!);
      return words.getClientRects()[0]!.left;
    })));
  expect(none).toHaveLength(7);
  expect(many).toEqual(none); // so they break into lines at the same place on every date
});

test("no name or number is cut off, at any width", async ({ page }) => {
  for (const [site, at] of [["small", "#date=2025-11-27&rule=rbi:nt:12848"], ["small", "#date=2027-01-01&rule=rbi:md:12951"], ["doubt", "#date=2027-01-01&rule=rbi:md:12961"]] as const) {
    await open(page, site, at);
    for (const width of [320, 390, 768, 1060, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await cut(page), `${at} at ${width} px`).toEqual([]);
    }
    await page.goto("about:blank");
  }
});

test("the keys and a screen reader go through the desk in the order in which it is seen", async ({ page }) => {
  await open(page, "small");
  const heading = page.locator("#day");
  await page.locator("#date").fill("2150-01-01"); // so that what is wrong with it stands there too
  await expect(page.locator("#date-said")).not.toBeEmpty();
  // from wide to narrow and back, as with zooming in and out
  for (const width of [1440, 900, 390, 320, 900, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(heading).toBeVisible();
    const back = await page.evaluate(() => {
      const shown = [...document.querySelectorAll<HTMLElement>(
        ".desk :is(h2, h3, p, button, input, summary, .handle)")].filter((e) => e.checkVisibility({ visibilityProperty: true }) && !e.matches(".hidden, .story, .tiles *, [aria-hidden]"));
      const box = (e: HTMLElement) => (e.matches(".handle") ? e.parentElement! : e).getBoundingClientRect();
      return shown.flatMap((e, i) => {
        const [a, b] = [shown[i - 1], e];
        if (!a) return [];
        const [x, y] = [box(a), box(b)];
        // the next one is below, or to the right
        const right = y.top >= x.bottom - 1 || y.left >= x.right - 1 || (y.left >= x.left && y.top >= x.top);
        return right ? [] : [`${b.textContent!.slice(0, 30)} after ${a.textContent!.slice(0, 30)}`];
      });
    });
    expect(back, `${width} px`).toEqual([]);
  }
});

test("a button and the line keep the keyboard when the page gets narrow, as with zooming in", async ({ page }) => {
  await open(page, "small");
  for (const own of [page.getByRole("button", { name: /^Today/ }), slider(page)]) {
    await own.focus();
    for (const width of [900, 390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(page.locator(".desk")).toHaveAttribute("data-columns", width > 1040 ? "2" : "1");
      await expect(page.locator(".plot > svg")).toHaveAttribute("width", String(await page.locator(".plot").evaluate((e) => e.clientWidth)));
      await expect(own).toBeFocused();
    }
  }
});

test("on a laptop the date and the days to go to are in one row", async ({ page }) => {
  for (const width of [1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    await open(page, "small");
    const middles = await page.locator("#day, #days > :not([role=status])").evaluateAll((all) =>
      all.map((e) => { const { top, height } = e.getBoundingClientRect(); return Math.round(top + height / 2); }));
    expect(Math.max(...middles) - Math.min(...middles), `${width} px: ${middles}`).toBeLessThan(6);
  }
});

test("the first look on a phone has the date, the line and most of the chart", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 660 }); // what a browser's own bars leave of 844
  await open(page, "small");
  await expect(page.locator("#day")).toBeInViewport({ ratio: 1 });
  await expect(page.locator(".grip")).toBeInViewport({ ratio: 1 });
  await expect(page.locator(".plot")).toBeInViewport({ ratio: 0.75 });
});

for (const [width, height] of [[390, 660], [360, 600], [320, 540]] as const) {
  test(`how old the data are stands on the first screen of a phone, ${width} px wide`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await open(page, "small");
    const asOf = page.locator("#as-of");
    await expect(asOf).toHaveText("RBI's site as of 22 December 2026, not later.");
    await expect(asOf).toBeInViewport({ ratio: 1 });
    const [date, own] = [(await page.locator("#day").boundingBox())!, (await asOf.boundingBox())!];
    expect(own.y - date.y - date.height).toBeLessThan(20);
  });
}

test("a page made wider says in full how old its data are", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "small");
  await page.setViewportSize({ width: 1280, height: 844 });
  await expect(page.locator("#as-of")).toHaveText("As RBI's site had it on 22 December 2026. What RBI has published since is not in here.");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator("#as-of")).toHaveText("RBI's site as of 22 December 2026, not later.");
});

test("on a phone the chart stays at the top while the rest scrolls under it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 500 });
  await open(page, "small");
  const at = await page.evaluate(() => {
    const top = (s: string) => document.querySelector(s)!.getBoundingClientRect().top;
    scrollTo(0, top(".tiles") + scrollY - 260);
    return { plot: top(".plot"), days: top(".days"), tiles: top(".tiles") };
  });
  expect(at.days).toBeLessThan(0); // what comes after the chart is long gone
  // a browser may scroll by whole pixels only
  expect(Math.abs(at.tiles - 260)).toBeLessThan(1);
  expect(Math.abs(at.plot)).toBeLessThan(1);
});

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
  for (const summary of await page.locator("summary").all()) await summary.click();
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
