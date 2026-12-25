// One tile for each rule. It must look as the status says, on every date, and say so in words.
import { see } from "../../src/shared/look.ts";
import { nameOf } from "../../src/shared/names.ts";
import type { Site } from "./sites.ts";
import { dataOf, expect, open, slider, test, tile } from "./shared.ts";

for (const site of ["small", "doubt"] as const satisfies Site[]) {
  test(`every tile looks as the status says, on every day on which one changes: ${site}`, async ({ page }) => {
    const data = await dataOf(site);
    const docs = [...data.docs.values()].sort((a, b) => (a.issued > b.issued || (a.issued === b.issued && a.id < b.id) ? -1 : 1));
    const days = [...new Set(data.files.graph.edges.flatMap((e) => [e.effective ?? e.observed]).concat(docs.map((d) => d.effective ?? d.issued)))]
      .filter((d) => d <= "2027-07-02").sort();
    expect(days.length).toBeGreaterThan(5);
    await open(page, site);
    for (const on of days) {
      await page.evaluate((d) => (location.hash = `#date=${d}`), on);
      await expect(slider(page)).toHaveAttribute("aria-valuetext", new RegExp(`^${Number(on.slice(8))} \\w+ ${on.slice(0, 4)}: `));
      const shown = await page.locator(".tiles > li:has(button)").evaluateAll((all) =>
        all.map((li) => [li.querySelector("button")!.getAttribute("aria-label"), (li as HTMLElement).dataset.look, li.querySelector("use")!.getAttribute("href")]));
      const right = docs.map((d) => {
        const { look, label } = see(data.graph, d.id, on);
        return [`${nameOf(data, d.id)}: ${label}`, look, `#sign-${look}`];
      });
      expect(shown, on).toEqual(right);
      // how many there are of each is counted in the key
      const key = await page.locator(".looks li").evaluateAll((all) => all.map((li) => [li.querySelector<HTMLElement>("[data-look]")!.dataset.look, Number(li.querySelector("strong")!.textContent)] as const));
      expect(key).toHaveLength(6);
      for (const [look, n] of key) expect(right.filter((r) => r[1] === look).length, `${look} on ${on}`).toBe(n);
    }
  });
}

test("each look has a sign and a ground of its own", async ({ page }) => {
  await open(page, "doubt");
  const own = await page.locator(".looks .tile").evaluateAll((all) =>
    all.map((t) => {
      const { backgroundColor, backgroundImage, borderStyle, borderColor } = getComputedStyle(t);
      const sign = document.querySelector(t.querySelector("use")!.getAttribute("href")!)!;
      return { sign: sign.innerHTML, ground: [backgroundColor, backgroundImage, borderStyle, borderColor].join() };
    }));
  expect(own).toHaveLength(6);
  expect(new Set(own.map((o) => o.sign)).size).toBe(6);
  expect(new Set(own.map((o) => o.ground)).size).toBe(6);
});

test("the keys go from tile to tile, and open one", async ({ page }) => {
  await open(page, "doubt");
  const tiles = page.locator(".tiles button");
  await tiles.first().focus();
  await page.keyboard.press("ArrowRight");
  await expect(tiles.nth(1)).toBeFocused();
  await expect(page.locator(".tip")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".tip")).toBeHidden();
  await page.keyboard.press("End");
  await expect(tiles.last()).toBeFocused();
  await page.keyboard.press("Home");
  await expect(tiles.first()).toBeFocused();
  await page.keyboard.press("ArrowDown");
  const [first, below] = [await tiles.first().boundingBox(), await page.locator(".tiles button:focus").boundingBox()];
  expect(below!.y).toBeGreaterThan(first!.y);
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Enter");
  await expect(page.locator("#rule-name")).toBeFocused();
  // only one of them is a stop on the way through the page
  await expect(page.locator(".tiles button[tabindex='0']")).toHaveCount(1);
});

test("a tile under the mouse says what it is", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28");
  await (await tile(page, "small", "rbi:nt:12848")).hover();
  await expect(page.locator(".tip")).toHaveText(/^Digital Lending Directions, 2025RBI\/2025-26\/36No longer in force on 28 Nov 2025$/);
});

test("the rules are there as a list in words", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28");
  await page.getByText("These rules as a list, with their names").click();
  const row = page.locator(".board tbody tr", { hasText: "Digital Lending" });
  await expect(row.locator("td").last()).toHaveText("Withdrawn");
  await page.getByRole("button", { name: /The day before/ }).click();
  await expect(row.locator("td").last()).toHaveText("In force");
  await row.getByRole("button").click();
  await expect(page.locator("#rule-name")).toHaveText("Digital Lending Directions, 2025");
});
