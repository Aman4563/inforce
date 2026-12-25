// Every number in a sentence comes from the data: with other data the page has other numbers. The ones
// expected here were counted by hand, by the dates on the cut pages. None comes from the page's code.
import { readFileSync, readdirSync } from "node:fs";
import type { Page } from "@playwright/test";
import { expect, open, slider, test } from "./shared.ts";

/** What the app's own data say. None of it may be in the page when it has other files. */
const OWN = ["9,191", "10,934", "3,612", "7,066", "1,294", "256"];

/** The chart (not yet withdrawn, not known), and the tiles in the order of their key: in force, changed
 * since, open question, not known, earlier edition, not yet, no longer. */
const DAYS = {
  small: [
    ["2025-11-27", "27 November 2025", 9, 5, [2, 0, 0, 0, 0, 6, 0], "Nothing that we know of changes on this day."],
    ["2025-11-28", "28 November 2025", 6, 5, [5, 0, 0, 0, 0, 2, 1],
      "RBI withdraws 9,445 circulars by its own count, and 7 by ours. Of the rules held here, 4 begin and 1 ends."],
    ["2026-12-25", "25 December 2026", 6, 0, [6, 0, 0, 0, 0, 1, 1], "Nothing that we know of changes on this day."],
  ],
  doubt: [
    ["2025-11-27", "27 November 2025", 8, 4, [4, 0, 1, 0, 0, 23, 0], "Nothing that we know of changes on this day."],
    ["2025-11-28", "28 November 2025", 17, 4, [10, 0, 3, 0, 0, 15, 0], "Of the rules held here, 8 begin."],
    ["2026-12-25", "25 December 2026", 26, 3, [19, 0, 3, 0, 0, 6, 0], "Nothing that we know of changes on this day."],
  ],
} as const;

const WORDS = {
  small: [
    "Circulars not yet withdrawn of the 27 we know of", "RBI withdrew 7 of them only on 28 November 2025:", "Of the 8 rules held here", "and the 8 pages held here",
    "among 8 rules held here and 17 known only by their number or date",
    "9,445 withdrawn 28 Nov 2025", "9,445 withdrawn on 28 November 2025", // the button, and the figure in the chart
    "RBI's notice of 28 November 2025 counts 9,445, and here 7 end on that day.",
    "8 pages of RBI's, held here", "17 circulars known by number", "1 of them has no number there, only a date",
    "Another 2 from RBI's lists", "0 pages held here have an amendment that it could not place", "RBI has updated 4 pages held here on a day for which we found no amendment",
  ],
  doubt: [
    "Circulars not yet withdrawn of the 36 we know of", "Of the 28 rules held here", "and the 28 pages held here",
    "among 28 rules held here and 8 known only by their number or date",
    "28 pages of RBI's, held here", "8 circulars known by number", "4 of them have no number there, only a date",
    "3 pages held here have an amendment that it could not place", "RBI has updated 4 pages held here on a day for which we found no amendment",
  ],
} as const;

const said = async (page: Page) => (await page.locator("body").innerText()).replace(/\s+/g, " ");

for (const site of ["small", "doubt"] as const) {
  test(`the numbers of three days: ${site}`, async ({ page }) => {
    for (const [on, day, inForce, unknown, looks, brings] of DAYS[site]) {
      await page.goto("about:blank");
      await open(page, site, `#date=${on}`);
      await expect(page.locator(".flag")).toContainText(`${inForce} not yet withdrawn${unknown} not known`);
      await expect(slider(page)).toHaveAttribute("aria-valuetext", `${day}: ${inForce} circulars not yet withdrawn, ${unknown} not known`);
      expect(await page.locator(".looks strong").allTextContents(), on).toEqual(looks.map(String));
      await expect(page.locator("#day-note")).toHaveText(brings);
    }
  });

  test(`the numbers in the words are those of the data it has: ${site}`, async ({ page }) => {
    await open(page, site);
    for (const summary of await page.locator("summary").all()) await summary.click();
    const text = await said(page);
    for (const n of OWN) expect(text).not.toMatch(new RegExp(`(?<![\\d,/.-])${n}(?![\\d,/])`));
    for (const words of WORDS[site]) expect(text).toContain(words);
    if (site === "doubt") expect(text).not.toMatch(/\d\+? withdrawn|RBI withdrew \d/);
  });
}

test("no year, date or count is written into the page's own text", () => {
  const page = new URL("../../", import.meta.url);
  const html = readFileSync(new URL("index.html", page), "utf8").replace(/<!--.*?-->|<svg.*?<\/svg>|<meta[^>]*>|<head>.*?<\/head>/gs, "");
  expect(html.replace(/<[^>]+>/g, " ")).not.toMatch(/\d/);
  const files = ["src/app", "src/shared"].flatMap((dir) =>
    readdirSync(new URL(dir, page)).filter((f) => f.endsWith(".ts") && f !== "dates.ts").map((f) => `${dir}/${f}`));
  expect(files.length).toBeGreaterThan(15);
  for (const file of files) {
    const code = readFileSync(new URL(file, page), "utf8").replace(/\/\*.*?\*\/|(?<![:"'`\w])\/\/[^\n]*/gs, "");
    // the text of strings, without what is put into them
    const strings = (code.match(/"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`/g) ?? []).map((s) => s.replace(/\$\{[^}]*\}/g, ""));
    const words = strings.filter((s) => /[a-z]{3,} [a-z]{2,}/i.test(s) && /\b(?:1[89]|20)\d\d\b|\b\d{1,3},\d{3}\b|\b\d{2,}\b/.test(s));
    expect(words, file).toEqual([]);
  }
});
