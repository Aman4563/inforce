// One tile for each rule. It must look as the status says, on every date, and say so in words.
import { see } from "../../src/shared/look.ts";
import { nameOf } from "../../src/shared/names.ts";
import type { Site } from "./sites.ts";
import { type Box, type Colour, contrast, dataOf, expect, ground, open, slider, test, tile } from "./shared.ts";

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
      expect(key).toHaveLength(7);
      for (const [look, n] of key) expect(right.filter((r) => r[1] === look).length, `${look} on ${on}`).toBe(n);
    }
  });
}

/** The tick, which stands for "in force" and nothing else. */
const TICK = "M3.4 8.6l3 3 6.2-7";

test("the tick means in force, and each look has a sign of its own", async ({ page }) => {
  await open(page, "doubt");
  const signs = await page.locator(".signs symbol").evaluateAll((all) =>
    all.map((s) => [s.id, [...s.children].map((c) => c.getAttribute("d") ?? c.tagName).join(" ")] as const));
  expect(signs.map(([id]) => id)).toEqual(["sign-on", "sign-part", "sign-doubt", "sign-unknown", "sign-edition", "sign-later", "sign-off"]);
  expect(new Set(signs.map(([, drawn]) => drawn)).size).toBe(7);
  expect(signs.filter(([, drawn]) => drawn === TICK).map(([id]) => id)).toEqual(["sign-on"]);
  // and the words beside each in the key are those of its look
  const key = await page.locator(".looks li").evaluateAll((all) => all.map((li) => [
    li.querySelector("use")!.getAttribute("href"), li.querySelector<HTMLElement>(".tile")!.dataset.look, li.textContent!.replace(/^\d+ /, "")]));
  expect(key).toEqual([
    ["#sign-on", "on", "in force"], ["#sign-part", "part", "changed since the text we read"],
    ["#sign-doubt", "doubt", "open question, or not in full"], ["#sign-unknown", "unknown", "not known"],
    ["#sign-edition", "edition", "earlier edition"], ["#sign-later", "later", "not yet in force"], ["#sign-off", "off", "no longer in force"],
  ]);
});

test("one sentence beside the key says why past dates stay open", async ({ page }) => {
  await open(page, "small");
  await expect(page.locator(".board-head > p")).toHaveText(
    "On past dates much stays open, as RBI often doesn't say when a rule stopped applying: on 28 November 2025 it withdrew 9,445 " +
      "circulars at once, some of them obsolete by then.");
  await open(page, "doubt"); // which has no list of RBI's
  await expect(page.locator(".board-head > p")).toHaveText("On past dates much stays open, as RBI often doesn't say when a rule stopped applying.");
});

test.describe("as it is drawn", () => {
  test.use({ mayFail: true }); // for its pictures WebKit adds a style of the test's own, which the policy refuses

  // 3 is what WCAG 2.2 asks between a shape and what is next to it (1.4.11).
  const LEAST = 3;

  test("no tile can be taken for one in force: its ground is of another brightness", async ({ page }) => {
    await open(page, "doubt");
    const drawn = new Map<string, Colour>();
    for (const tile of await page.locator(".looks .tile").all()) drawn.set((await tile.getAttribute("data-look"))!, await ground(page, (await tile.boundingBox())!));
    expect(drawn.size).toBe(7);
    for (const [look, colour] of drawn) {
      if (look !== "on") expect(contrast(drawn.get("on")!, colour), look).toBeGreaterThan(LEAST);
    }
  });

  /** A rule and a day for each look. */
  const LOOKS: [string, Site, string][] = [
    ["on", "small", "#rule=rbi:md:12951"],
    ["part", "small", "#date=2027-04-01&rule=rbi:md:12951"],
    ["doubt", "doubt", "#rule=rbi:md:12961"],
    ["unknown", "small", "#date=2026-12-21&rule=rbi:nt:12711"],
    ["edition", "doubt", "#date=2012-01-01&rule=rbi:ref:RBI/2010-11/902"],
    ["later", "small", "#rule=rbi:nt:13755"],
    ["off", "small", "#rule=rbi:nt:12848"],
  ];
  for (const colorScheme of ["light", "dark"] as const) {
    test(`no card can be taken for one of a rule in force, ${colorScheme}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      const drawn = new Map<string, Colour>();
      for (const [look, site, hash] of LOOKS) {
        await page.goto("about:blank");
        await open(page, site, hash);
        const state = page.locator(".rule-state");
        await expect(state).toHaveAttribute("data-look", look);
        await state.scrollIntoViewIfNeeded();
        drawn.set(look, await ground(page, (await state.boundingBox())!));
      }
      for (const [look, colour] of drawn) {
        if (look !== "on") expect(contrast(drawn.get("on")!, colour), look).toBeGreaterThan(LEAST);
      }
    });
  }

  test("the chart draws what is not yet withdrawn from the foot up, and above it, in another way, what is not known", async ({ page }) => {
    await open(page, "small");
    let column = { foot: 0, area: [0, 0], band: [0, 0] };
    for (const [on, inForce, unknown] of [["2026-06-01", 8, 5], ["2025-12-15", 6, 5], ["2025-09-01", 9, 5]] as const) {
      await page.evaluate((d) => (location.hash = `#date=${d}`), on);
      await expect(page.locator(".flag")).toContainText(`${inForce} not yet withdrawn${unknown} not known`);
      // from where to where each of the two is filled, on the day that the line is on
      column = await page.evaluate(() => {
        const svg = document.querySelector<SVGSVGElement>(".plot svg")!;
        const at = svg.getBoundingClientRect();
        const line = document.querySelector(".handle")!.getBoundingClientRect();
        const filled = (name: string) => {
          const shape = svg.querySelector<SVGGeometryElement>(name)!;
          const all = Array.from({ length: Math.floor(at.height) }, (_, y) => y).filter((y) => shape.isPointInFill({ x: line.x + line.width / 2 - at.x, y }));
          return [at.y + all[0]!, at.y + all.at(-1)! + 1];
        };
        return { foot: svg.querySelector(".base")!.getBoundingClientRect().y, area: filled(".area"), band: filled(".band") };
      });
      const { foot, area, band } = column;
      expect(Math.abs(area[1]! - foot), on).toBeLessThan(2);
      expect(Math.abs(band[1]! - area[0]!), on).toBeLessThan(2);
      expect((band[1]! - band[0]!) / (area[1]! - area[0]!), on).toBeCloseTo(unknown / inForce, 1);
    }
    const { x } = (await page.locator(".handle").boundingBox())!;
    const beside = ([top, foot]: number[]): Box => ({ x: Math.round(x) - 18, y: (top! + foot!) / 2 - 8, width: 12, height: 16 });
    expect(contrast(await ground(page, beside(column.area)), await ground(page, beside(column.band)))).toBeGreaterThan(1.5);
  });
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
  await expect(page.locator(".tip")).toHaveText(/^Digital Lending Directions, 2025RBI\/2025-26\/36On 28 Nov 2025: No longer in force$/);
});

test("the rules are there as a list in words", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28");
  await page.getByText("These rules as a list, with their names").click();
  const row = page.locator(".board tbody tr", { hasText: "Digital Lending" });
  await expect(row.locator("td").last()).toHaveText("Withdrawn");
  await page.getByRole("button", { name: /Before the big change/ }).click();
  await expect(row.locator("td").last()).toHaveText("In force");
  await row.getByRole("button").click();
  await expect(page.locator("#rule-name")).toHaveText("Digital Lending Directions, 2025");
});
