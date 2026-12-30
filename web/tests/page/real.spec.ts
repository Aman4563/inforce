// The app's own data, on the machine that holds them: `npm run test:real`. The five cases again,
// every tile on many days, and how long it takes.
import type { Page } from "@playwright/test";
import { see } from "../../src/shared/look.ts";
import { nameOf } from "../../src/shared/names.ts";
import { longDate } from "../../src/shared/dates.ts";
import { made } from "../unit/shared.ts";
import { CASES, check } from "./cases.ts";
import { TODAY, dataOf, day, daysOf, expect, open, places, slider, test, tile } from "./shared.ts";

test.describe.configure({ mode: "serial" });

const HELD = CASES.filter((c) => c.held);
for (const c of HELD) {
  test(`the day before and the day: ${c.what}`, async ({ page }) => check(page, "corpus", c));
}

test("five of the cases are held", () => expect(HELD).toHaveLength(5));

/** Counted with Python in the files that have this hash: the held pages that have a later edition,
 * those of which it is open from a day on whether they still applied, and for three days the chart and
 * the tiles in the order of their key. Other files need numbers of their own. */
const COUNTED = {
  hash: "f3a15843",
  editions: 51,
  late: 55,
  days: [
    ["2025-11-27", "27 November 2025", ["9,128", "1,476"], [19, 0, 48, 24, 51, 93, 21], "Nothing that we know of changes on this day."],
    ["2025-11-28", "28 November 2025", ["103", "1,392"], [39, 0, 3, 20, 4, 57, 133],
      "RBI withdraws 9,445 circulars by its own count, and 9,181 by ours. Of the rules held here, 36 begin and 112 end."],
    ["2026-12-25", "25 December 2026", ["96", "74"], [86, 0, 3, 0, 0, 8, 159], "Nothing that we know of changes on this day."],
  ],
} as const;

test("the numbers of three days are those that were counted apart from the page", async ({ page }) => {
  expect(made("corpus")!.python.index_hash.slice(0, 8), "the files that the numbers were counted in").toBe(COUNTED.hash);
  for (const [on, name, [inForce, unknown], looks, brings] of COUNTED.days) {
    await page.goto("about:blank");
    await open(page, "corpus", `#date=${on}`);
    await expect(page.locator(".flag")).toContainText(`${inForce} not yet withdrawn${unknown} not known`);
    await expect(slider(page)).toHaveAttribute("aria-valuetext", `${name}: ${inForce} circulars not yet withdrawn, ${unknown} not known`);
    expect(await page.locator(".looks strong").allTextContents(), on).toEqual(looks.map(String));
    await expect(page.locator("#day-note")).toHaveText(brings);
  }
  const unsure = page.locator("#about section", { hasText: "Where it is not sure" });
  await expect(unsure).toContainText(`${COUNTED.editions} pages held here are earlier editions of a yearly text.`);
  await expect(unsure).toContainText(`${COUNTED.late} pages held here have the sign of an open question from the first 1 July`);
});

test("of three Directions on one subject only the last looks in force, and the others say what they know", async ({ page }) => {
  await open(page, "corpus", "#date=2020-01-01&rule=rbi:nt:3622");
  for (const [id, look] of [["rbi:nt:3622", "edition"], ["rbi:nt:4494", "off"], ["rbi:nt:10621", "on"]] as const) {
    await expect(await tile(page, "corpus", id), id).toHaveAttribute("data-look", look);
  }
  await expect(page.locator(".rule-state")).toContainText("RBI doesn't say when this one stopped applying.");
  const after = page.locator(".part", { hasText: "What replaced it" });
  await expect(after).toContainText("RBI doesn't say. A later edition of it exists: ");
  await after.getByRole("button").click();
  await expect(page.locator(".numbers")).toContainText("Issued 1 July 2008");
});

test("four Directions of 2025 that began later than they were issued say when, and never look certain before", async ({ page }) => {
  const state = page.locator(".rule-state");
  for (const [id, on, look, head, says] of [
    ["rbi:nt:12873", "2025-08-01", "later", "Not yet in force", "Begins on 1 October 2025"],
    ["rbi:nt:12888", "2025-10-01", "doubt", "In force, not yet for all or in full", "from 1 January 2026"],
    ["rbi:nt:12889", "2025-10-01", "doubt", "In force, not yet for all or in full", "from 1 April 2026"],
    ["rbi:nt:12878", "2025-10-01", "doubt", "In force, not yet for all or in full", "from 1 January 2026"],
  ] as const) {
    await page.goto("about:blank");
    await open(page, "corpus", `#date=${on}&rule=${id}`);
    await expect(state, id).toHaveAttribute("data-look", look);
    await expect(state.locator("strong"), id).toHaveText(head);
    await expect(state, id).toContainText(says);
    await expect(state, id).toContainText("We haven't read its own page.");
  }
});

test("a rule of which only the day of an update is known is drawn from before the day of its question", async ({ page }) => {
  await open(page, "corpus", "#date=2023-06-30&rule=rbi:nt:12267"); // which RBI showed by 14 October 2022
  const life = page.locator('.life[data-role="self"]');
  for (const part of [".bar.sure", ".bar.open"]) expect((await life.locator(part).boundingBox())!.width, part).toBeGreaterThan(5);
  await expect(page.locator(".now")).toBeVisible();
});

test("where nothing is known in the place of a rule, the card lists the Directions of 28 November 2025", async ({ page }) => {
  await open(page, "corpus", "#date=2020-01-01&rule=rbi:nt:480");
  const own = page.locator(".rule-state");
  await expect(own.locator("strong")).toHaveText("Not withdrawn yet, may have lapsed");
  await expect(own.locator(".step")).toHaveText("Look for newer Directions on the subject from before this date. If none is here, ask RBI.");
  const after = page.locator(".part", { hasText: "What replaced it" });
  await expect(after).toContainText("none: for NBFCs, look for its subject among the 35 Directions of 28 November 2025 held here.");
  await after.getByRole("button", { name: "the 35 Directions of 28 November 2025" }).click();
  await expect(page.locator("#query-said")).toHaveText(
    "47 rules found. RBI issued these only on 28 November 2025, so none of them applied on 1 January 2020. They show what came later on a subject, not what held then. The first 35:");
  const found = page.locator(".found li");
  await expect(found).toHaveCount(35);
  for (const text of await found.allInnerTexts()) expect(text).toMatch(/Directions, 2025[\s\S]*issued 28 Nov 2025/);
});

test("what is counted opens below the chart, and the rule that it names opens from there", async ({ page }) => {
  await open(page, "corpus");
  const named = page.locator(".chart .fold").getByRole("button");
  await expect(named).toBeHidden();
  await page.getByText("What is counted here").click();
  const name = (await named.textContent())!;
  expect(name).toContain("on storing payment data");
  await named.click();
  await expect(page.locator(".numbers")).toContainText(name.match(/\d{4}/)![0]);
  await expect(page.locator("#rule-name")).toBeInViewport();
});

test("a supervision rule points to the Directions that RBI's text shows, or to both sets with who issued them", async ({ page }) => {
  await open(page, "corpus", "#date=2022-05-05&rule=rbi:nt:10999");
  const after = page.locator(".part", { hasText: "What replaced it" });
  await expect(after).toContainText("none: for NBFCs, look for its subject among the 9 Directions of 31 July 2026 held here.");
  await after.getByRole("button", { name: "the 9 Directions of 31 July 2026" }).click();
  await expect(page.locator("#query-said")).toHaveText(
    "10 rules found. RBI issued these only on 31 July 2026, so none of them applied on 5 May 2022. They show what came later on a subject, not what held then. The first 9:");
  const found = page.locator(".found li");
  await expect(found).toHaveCount(9);
  for (const text of await found.allInnerTexts()) expect(text).toMatch(/Directions, 2026[\s\S]*issued 31 Jul 2026/);
  await page.goto("about:blank");
  await open(page, "corpus", "#rule=rbi:nt:12603");
  await expect(after).toContainText("look for its subject among the 9 Directions of 31 July 2026 or the 35 of 28 November 2025 held here. " +
    "The first are by the Department of Supervision, on whose list it is.");
});

test("an end that was read from the subject of a clause says who read it, and for whom it holds", async ({ page }) => {
  const state = page.locator(".rule-state");
  for (const [id, head, says] of [
    ["rbi:nt:12290", "No longer in force", "Repealed from 31 July 2026 by"],
    ["rbi:nt:12562", "Ended for NBFCs, not known for others", "For NBFCs it ended on 31 July 2026, repealed by"],
  ] as const) {
    await page.goto("about:blank");
    await open(page, "corpus", `#date=2026-09-01&rule=${id}`);
    await expect(state.locator("strong"), id).toHaveText(head);
    await expect(state, id).toContainText(says);
    await expect(state, id).toContainText("A language model read that this is one of them, and nobody has confirmed that yet.");
  }
});

test("every tile looks as the status says, on each day of change since November 2025 and on some before", async ({ page }) => {
  test.setTimeout(120_000);
  const data = await dataOf("corpus");
  const docs = [...data.docs.values()].sort((a, b) => (a.issued > b.issued || (a.issued === b.issued && a.id < b.id) ? -1 : 1));
  const turns = [...new Set(data.files.graph.edges.map((e) => e.effective ?? e.observed))].sort();
  const late = turns.filter((d) => d >= "2025-11-01");
  const early = turns.filter((d) => d < "2025-11-01" && d > "1998-01-01");
  const days = [...early.filter((_, i) => i % Math.ceil(early.length / 60) === 0), "2025-11-27", TODAY, ...late];
  await open(page, "corpus");
  let looked = 0;
  for (const on of days) {
    await page.evaluate((d) => (location.hash = `#date=${d}`), on);
    await expect(day(page)).toHaveText(longDate(on));
    const shown = await page.locator(".tiles > li:has(button)").evaluateAll((all) =>
      all.map((li) => `${(li as HTMLElement).dataset.look} ${li.querySelector("button")!.getAttribute("aria-label")}`));
    expect(shown, on).toEqual(docs.map((d) => {
      const { look, label } = see(data.graph, d.id, on);
      return `${look} ${nameOf(data, d.id)}: ${label}`;
    }));
    looked += shown.length;
  }
  console.log(`${looked} tiles on ${days.length} days are as the status says`);
});

test("nothing moves out from under the pointer while the date changes, on any day and at any width", async ({ page }) => {
  test.setTimeout(120_000);
  for (const width of [320, 360, 390, 430, 600, 768, 1024, 1120, 1240, 1250, 1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    await open(page, "corpus");
    expect(await places(page, await daysOf("corpus")), `${width} px`).toHaveLength(1);
  }
});

test("every rule opens on a phone, with its own name in full and the look that the status says", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 390, height: 844 });
  const data = await dataOf("corpus");
  await open(page, "corpus");
  const days = ["2025-11-27", "2025-11-28", TODAY, "2027-04-02"];
  const asked = [...data.docs.keys(), ...data.stubs.keys()].map((id, i) => [id, days[i % days.length]!] as const);
  const shown = await page.evaluate(async (all) => {
    const out: string[] = [];
    for (const [id, on] of all) {
      const heard = new Promise((r) => addEventListener("hashchange", r, { once: true }));
      location.hash = `#date=${on}&rule=${id}`;
      await heard;
      const cut = [...document.querySelectorAll<HTMLElement>("#rule *")].filter(
        (e) => e.clientWidth > 1 && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === "hidden");
      out.push(`${document.querySelector("#rule-name")?.textContent}: ${document.querySelector<HTMLElement>(".rule-state")?.dataset.look}${
        cut.map((e) => `, cut off: ${e.textContent}`).join("")}`);
    }
    return out;
  }, asked);
  expect(shown).toEqual(asked.map(([id, on]) => `${nameOf(data, id)}: ${see(data.graph, id, on).look}`));
  console.log(`${shown.length} rules opened`);
});

test.describe("how long it takes", () => {
  test.use({ ownClock: true });

  /** How long each kind of work takes while the line goes over many dates. */
  async function times(page: Page, slower: number) {
    const cdp = await page.context().newCDPSession(page);
    await page.addInitScript(() => {
      const all: Record<string, number[]> = {};
      (window as any).took = all;
      new PerformanceObserver((list) => {
        for (const e of list.getEntries()) (all[e.name] ??= []).push(e.duration);
      }).observe({ type: "measure" });
    });
    await open(page, "corpus");
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: slower });
    const plot = (await page.locator(".plot").boundingBox())!;
    await page.evaluate(() => { for (const k of Object.keys((window as any).took)) delete (window as any).took[k]; });
    const y = plot.y + plot.height / 2;
    const today = (await page.locator(".handle").boundingBox())!;
    await page.mouse.move(today.x + 1, y);
    await page.mouse.down();
    for (let x = today.x; x > plot.x; x -= 2) {
      await page.mouse.move(x, y);
      await page.evaluate(() => new Promise(requestAnimationFrame));
    }
    await page.mouse.up();
    await slider(page).press("Home");
    await page.getByRole("searchbox").pressSequentially("DOR.STR.REC.258");
    await expect(page.locator(".found button").first()).toBeVisible();
    const took = await page.evaluate(() => (window as any).took as Record<string, number[]>);
    const out: Record<string, { n: number; median: number; p95: number; most: number }> = {};
    for (const [name, all] of Object.entries(took)) {
      const s = [...all].sort((a, b) => a - b);
      const at = (q: number) => Math.round(s[Math.min(Math.floor(s.length * q), s.length - 1)]! * 100) / 100;
      out[name] = { n: s.length, median: at(0.5), p95: at(0.95), most: at(1) };
    }
    return out;
  }

  for (const [slower, limit] of [[1, 8], [4, 50]] as const) {
    test(`all statuses of a date within ${limit} ms${slower > 1 ? `, ${slower} times slower` : ""}`, async ({ page }) => {
      test.setTimeout(120_000);
      const took = await times(page, slower);
      console.log(`${slower}x`, JSON.stringify(took));
      expect(took.statuses!.n).toBeGreaterThan(100);
      expect(took.statuses!.most).toBeLessThan(limit);
    });
  }

  test("how long the page takes to be ready", async ({ page }) => {
    await open(page, "corpus");
    const ready = await page.evaluate(() => {
      const [nav] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
      const files = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
      return { ready: Math.round(performance.now()), dom: Math.round(nav!.domContentLoadedEventEnd), bytes: files.reduce((n, f) => n + f.decodedBodySize, nav!.decodedBodySize), files: files.length };
    });
    console.log(JSON.stringify(ready));
  });
});
