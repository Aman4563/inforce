// Every number in a sentence comes from the data: with other data the page has other numbers.
import { readFileSync, readdirSync } from "node:fs";
import { biggestDay, heldOn } from "../../src/app/chart.ts";
import { TODAY, dataOf, expect, open, test } from "./shared.ts";

/** What the app's own data say. None of it may be in the page when it has other files. */
const OWN = ["8,419", "10,128", "3,549", "6,323", "256"];

for (const site of ["small", "doubt"] as const) {
  test(`the numbers are those of the data it has: ${site}`, async ({ page }) => {
    const data = await dataOf(site);
    await open(page, site);
    for (const summary of await page.locator("summary").all()) await summary.click();
    const text = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    for (const n of OWN) expect(text).not.toMatch(new RegExp(`(?<![\\d,/.-])${n}(?![\\d,/])`));
    const { in_force, unknown } = heldOn(data.timeline, TODAY);
    for (const words of [
      `the ${data.timeline.known} circulars that we know of`,
      `the ${data.docs.size} pages held here`,
      `The ${data.docs.size} rules held here, newest first`,
      `among ${data.docs.size} rules held here and ${data.stubs.size} known by number`,
      `${in_force} in force`,
      `${unknown} not known`,
      `${data.stubs.size} circulars known by number`,
    ]) expect(text).toContain(words);
    const big = biggestDay(data.timeline);
    if (big === null) expect(text).not.toMatch(/\d withdrawn/);
    else expect(text).toContain(`${big.circulars} withdrawn`);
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
