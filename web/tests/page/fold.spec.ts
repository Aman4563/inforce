// What the page says at first, and what it keeps for those who ask: nothing is left out, and no doubt is hidden.
import type { Page } from "@playwright/test";
import { Changes } from "../../src/shared/changes.ts";
import { coversText, dayLines, plain } from "../../src/shared/words.ts";
import { dataOf, expect, open, slider, test } from "./shared.ts";

/** The sections near the end: their heading, whether a part of them is folded, and what stands there closed. */
const sections = (page: Page, id: string) => page.locator(`#${id} section`).evaluateAll((all) => all.map((e) => ({
  title: e.querySelector("h3")!.textContent!, folds: e.querySelectorAll("details").length, open: e.querySelectorAll("details[open]").length,
  seen: [...e.children].filter((c) => c.matches("p")).map((c) => c.textContent!.trim()),
})));

test("under the chart stands what its line means, and how it counts when asked for", async ({ page }) => {
  await open(page, "small");
  const counted = page.locator(".chart .counted");
  await expect(counted).toHaveCount(5);
  // what keeps a reader from a wrong conclusion is there unasked
  await expect(counted.nth(0)).toContainText("Such a circular may not have applied any more.");
  await expect(counted.nth(1)).toHaveText("Rules in force for banks and other firms are not counted, so the fall looks deeper than it was.");
  for (const i of [0, 1]) await expect(counted.nth(i)).toBeVisible();
  for (const i of [2, 3, 4]) await expect(counted.nth(i)).toBeHidden();
  await page.getByText("What is counted here").click();
  for (const i of [2, 3, 4]) await expect(counted.nth(i)).toBeVisible();
  await expect(counted.nth(2)).toContainText("This counts RBI's lists of withdrawn circulars");
  await expect(counted.nth(4)).toContainText("are mostly circulars that RBI lists as withdrawn without giving the day");
});

test("near the end each part says its point in whole sentences, and every doubt stands open", async ({ page }) => {
  for (const site of ["small", "doubt"] as const) {
    await page.goto("about:blank");
    await open(page, site);
    const about = await sections(page, "about"), checked = await sections(page, "checked");
    for (const { title, seen, open } of [...about, ...checked]) {
      expect(open, title).toBe(0);
      expect(seen.length, title).toBeGreaterThan(0);
      for (const text of seen) expect(text, title).toMatch(/^[A-Z\d“].*[.]$/s);
    }
    const whole = [...about, ...checked].filter((s) => s.folds === 0).map((s) => s.title);
    expect(whole).toEqual(expect.arrayContaining(["Not in here", "Where it is not sure", "What is still open"]));
    if (site === "small") expect(whole).toContain("By subject"); // nobody has confirmed those words
    const unsure = page.locator("#about section", { hasText: "Where it is not sure" });
    for (const words of ["A program read these pages, not a lawyer.", "could not place.", "Nobody has confirmed"]) {
      await expect(unsure.locator(":scope > p").filter({ hasText: words })).toBeVisible();
    }
    // that a text isn't on its page is a lack too
    const covers = coversText(await dataOf(site)).trim();
    if (covers !== "") await expect(page.locator("#about section > p").filter({ hasText: covers })).toBeVisible();
    const compared = page.locator("#checked section", { hasText: "How it was compared" });
    await expect(compared.locator(":scope > p")).toHaveText("A language model compared 60 pairs of a rule and a date with RBI's own pages. " +
      "Something was wrong for 10 of them, and has been corrected since. No person has repeated this yet, and no lawyer has checked any of it.");
    for (const summary of await page.locator("#about summary, #checked summary").all()) {
      const more = summary.locator("xpath=../p").first();
      await expect(more).toBeHidden();
      await summary.click();
      await expect(more).toBeVisible();
    }
  }
});

test("each button that opens a part says which", async ({ page }) => {
  await open(page, "small");
  const names = await page.locator("#about summary, #checked summary").allTextContents();
  expect(names.length).toBeGreaterThan(3);
  for (const name of names) expect(name).toMatch(/^More: .{8,}/);
  expect(new Set(names).size).toBe(names.length);
});

test("of the days to come the first is open, and a later one says in its row what it brings", async ({ page }) => {
  await open(page, "doubt", "#date=2000-01-01");
  const data = await dataOf("doubt");
  const changes = new Changes(data);
  const days = page.locator(".days-ahead > li");
  await expect(days).toHaveCount(4);
  await expect(days.first().locator("details")).toHaveCount(0);
  await expect(days.first().locator(".what")).toBeVisible();
  // every later day: its row says all that the day brings, and the lists below it have as many rules as the data
  const later = page.getByRole("button", { name: /^Show later days/ });
  while (await later.count() > 0) await later.click();
  const all = changes.after("2000-01-01", changes.count("2000-01-01"));
  await expect(days).toHaveCount(all.length);
  await expect(days.nth(1).locator(".what")).toBeHidden();
  await days.nth(1).locator("summary").click();
  await expect(days.nth(1).locator(".what")).toBeVisible();
  const seen = await days.evaluateAll((rows) => rows.slice(1).map((row) => ({
    brings: row.querySelector("summary .brings")!.textContent,
    groups: Object.fromEntries([...row.querySelectorAll(".group")].map((g) => [g.querySelector("h4")!.textContent!,
      g.querySelectorAll(":scope > ul > li").length + Number(/Show (\d+) more/.exec(g.textContent!)?.[1] ?? 0)])),
  })));
  const expected = all.slice(1).map((d) => ({
    brings: dayLines(d).map(plain).join(" "),
    groups: Object.fromEntries(([
      ["Changed", d.changed], ["Begins", d.begin], ["Ends", d.end], ["Applies more widely", d.wider], ["No longer certain", d.unsettled],
      ["Text updated by RBI, what changed isn't known here", d.updated], ["Ends, known by number only", d.endOthers],
    ] as const).filter(([, rules]) => rules.length > 0).map(([title, rules]) => [title, rules.length])),
  }));
  expect(seen).toEqual(expected);
  // or else this would prove little
  expect(all.slice(1).some((d) => dayLines(d).length > 1), "a day with two sentences").toBe(true);
  expect(all.slice(1).some((d) => d.end.length > 0), "a day on which a rule ends").toBe(true);
});

test("a day that was opened stays open while the date moves, and can be shown above", async ({ page }) => {
  await open(page, "doubt", "#date=2024-01-01");
  const second = page.locator(".days-ahead > li").nth(1);
  const name = (await second.getByRole("heading").first().textContent())!;
  const same = page.locator(".days-ahead > li", { has: page.getByRole("heading", { name, exact: true }) });
  await second.locator("summary").click();
  await slider(page).press("ArrowRight");
  await expect(page.locator("#day")).not.toHaveText("1 January 2024");
  await expect(same.locator("details")).toHaveJSProperty("open", true);
  await expect(page.locator(".days-ahead details[open]")).toHaveCount(1);
  // and one that was closed again stays closed
  await same.locator("summary").click();
  await slider(page).press("ArrowRight");
  await expect(page.locator("#day")).toHaveText("3 January 2024");
  await expect(page.locator(".days-ahead details[open]")).toHaveCount(0);
  await same.locator("summary").click();
  await same.getByRole("button", { name: `Show ${name} above` }).click();
  await expect(page.locator("#day")).toHaveText(name);
  await expect(page.locator("#day")).toBeInViewport();
});

test("the button at the top puts the cursor in the field that finds a rule", async ({ page, isMobile }) => {
  for (const width of [390, 1440]) {
    if (!isMobile) await page.setViewportSize({ width, height: 800 });
    for (const how of ["pointer", "key"] as const) {
      await page.goto("about:blank");
      await open(page, "small");
      const button = page.getByRole("navigation").getByRole("link", { name: "Find a rule" });
      await expect(button).toBeInViewport({ ratio: 1 });
      if (how === "key") {
        await button.focus();
        await page.keyboard.press("Enter");
      } else if (isMobile) await button.tap();
      else await button.click();
      await expect(page.getByRole("searchbox")).toBeFocused();
      await expect(page.getByRole("searchbox")).toBeInViewport({ ratio: 1 });
      await page.keyboard.type("gold");
      await expect(page.locator("#query")).toHaveValue("gold");
    }
  }
});

test("the button at the top takes no room from the first screen", async ({ page }) => {
  await open(page, "small");
  for (const width of [320, 360, 390, 413, 414, 600, 1000, 1440]) {
    await page.setViewportSize({ width, height: 660 });
    const { bar, apart } = await page.locator(".top").evaluate((e) => {
      const middles = [e.firstElementChild!, ...e.querySelectorAll("a")].filter((x) => x.getClientRects().length > 0)
        .map((x) => x.getBoundingClientRect()).map(({ top, bottom }) => (top + bottom) / 2);
      return { bar: e.getBoundingClientRect().height, apart: Math.max(...middles) - Math.min(...middles) };
    });
    expect(apart, `one row at ${width}`).toBeLessThan(6);
    expect(bar, `height at ${width}`).toBeLessThanOrEqual(width > 720 ? 74 : 60); // as with plain links
  }
});

test("the ring round the field for any date does not lie on its words", async ({ page }) => {
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    await open(page, "small");
    await page.locator("#date").focus();
    const { ring, inner } = await page.locator(".field-date").evaluate((e) => ({
      ring: getComputedStyle(e).outlineStyle, inner: getComputedStyle(e.querySelector("input")!).outlineStyle }));
    expect([ring, inner]).toEqual(["solid", "none"]);
    await page.locator(".ask-day input").focus();
    await expect(page.locator(".ask-day input")).toHaveCSS("outline-style", "solid");
    await expect(page.locator(".field-date")).toHaveCSS("outline-style", "none");
  }
});
