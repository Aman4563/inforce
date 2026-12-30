// One rule: what holds on the date and why, what replaced it, and each amendment.
import { CASES, check } from "./cases.ts";
import { see } from "../../src/shared/look.ts";
import { numbersOf } from "../../src/shared/names.ts";
import type { Site } from "./sites.ts";
import { TODAY, dataOf, day, expect, open, slider, test, tile } from "./shared.ts";

/** One rule for each look that there is today. */
async function looks(site: Site): Promise<[string, string][]> {
  const { docs, stubs, graph } = await dataOf(site);
  const found = new Map<string, string>();
  for (const id of [...docs.keys(), ...stubs.keys()]) {
    const { look } = see(graph, id, TODAY);
    if (!found.has(look)) found.set(look, id);
  }
  return [...found].map(([look, id]) => [id, look]);
}

for (const c of CASES) {
  test(`the day before and the day: ${c.what}`, async ({ page }) => check(page, c.site, c));
}

test("a rule in force before its amendment has a full tile, and after it not", async ({ page }) => {
  await open(page, "small", "#date=2027-03-31");
  const own = await tile(page, "small", "rbi:md:12951");
  await expect(own).toHaveAttribute("data-look", "on");
  await slider(page).press("ArrowRight");
  await expect(own).toHaveAttribute("data-look", "part");
  await expect(own.locator("button")).toHaveAttribute("aria-label", "Securitisation Transactions Directions, 2025: In force, changed since the text we read");
});

test("what replaced it, and what it replaced, can be opened", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28&rule=rbi:nt:12848");
  const after = page.locator(".part", { hasText: "What replaced it" });
  await expect(after).toContainText("Credit Facilities Directions, 2025");
  await expect(after).toContainText("replaced it from 28 November 2025");
  await expect(after.locator(".sign")).toHaveAttribute("data-look", "on");
  await page.getByRole("button", { name: /Before the big change/ }).click();
  await expect(after.locator(".sign")).toHaveAttribute("data-look", "later");
  await after.getByRole("button").click();
  await expect(page.locator("#rule-name")).toHaveText("Credit Facilities Directions, 2025");
  await expect(page.locator(".part", { hasText: "What it replaced" })).toContainText("Digital Lending Directions, 2025");
});

test("where we know of nothing in its place, that is said, and a list to look through is shown when asked", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28&rule=rbi:nt:12836");
  const after = page.locator(".part", { hasText: "What replaced it" });
  await expect(after).toContainText(
    "We don't know which rule took its place. That doesn't mean there is none: look for its subject among the 3 Directions of 28 November 2025 held here.");
  await after.getByRole("button", { name: "the 3 Directions of 28 November 2025" }).click();
  await expect(page.getByRole("searchbox")).toHaveValue("28 November 2025");
  await expect(page.locator("#query-said")).toHaveText("4 rules found. The first 3:");
  await expect(page.locator(".found li")).toHaveCount(3);
  for (const found of await page.locator(".found strong").allInnerTexts()) expect(found).toMatch(/Directions, 2025$/);
  await expect(page.locator("#find-title")).toBeInViewport();
  await expect(page.locator("#find")).toBeFocused();
  // the rule is still there, and what somebody types next finds as many as before
  await expect(page.locator("#rule-name")).toHaveText("DOR.LRG.REC.18/03.10.001/2025-26");
  await page.getByRole("searchbox").fill("2025");
  await expect(page.locator(".found li")).toHaveCount(8);
});

test("a repeal is not called a replacement", async ({ page }) => {
  await open(page, "small", "#date=2026-12-04&rule=rbi:md:12765");
  await expect(page.locator(".part", { hasText: "What replaced it" })).toContainText(/RBI\/2026-27\/325 repealed it from 4 December 2026$/);
});

test("each amendment with its day and paragraphs, those to come marked", async ({ page }) => {
  await open(page, "small", "#rule=rbi:md:12951");
  const own = page.locator(".amendments li").first();
  await expect(own).toHaveText(/^1 Apr 2027RBI\/2026-27\/306 replaces paragraphs 26 and 27 and adds new text\.$/);
  await expect(own).not.toHaveAttribute("data-past");
  await own.getByRole("button", { name: "RBI/2026-27/306" }).click();
  await expect(page.locator("#rule-name")).toHaveText("Securitisation Transactions Amendment Directions, 2026");
  await expect(page.locator(".rule-state")).toContainText("Begins on 1 April 2027.");
});

test("the drawing has a line for each, and the date crosses them", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28&rule=rbi:nt:12848");
  const lives = page.locator(".life");
  await expect(lives).toHaveCount(2);
  await expect(lives.nth(0)).toHaveText("Digital Lending Directions, 20258 May 2025 – 28 Nov 2025");
  await expect(lives.nth(1)).toHaveText("Credit Facilities Directions, 2025from 28 Nov 2025");
  const x = async (of: string) => (await page.locator(of).boundingBox())!;
  const [old, now] = [await x(".life:nth-child(1) .bar"), await x(".now")];
  expect(Math.abs(old.x + old.width - (now.x + now.width / 2))).toBeLessThan(2);
  await slider(page).press("PageDown");
  await expect(page.locator(".now span")).toHaveText("29 Oct 2025");
  expect((await x(".now")).x).toBeLessThan(now.x);
});

test("the part of a life of which it is open if the rule still held has the colour of that question", async ({ page }) => {
  await open(page, "small", "#date=2023-06-30&rule=rbi:nt:12407"); // withdrawn on 1 January 2026, open from 1 July 2023
  const life = page.locator('.life[data-role="self"]');
  const [sure, asks] = [life.locator(".bar.sure"), life.locator(".bar.open")];
  const colour = (el: typeof sure) => el.evaluate((e) => getComputedStyle(e).backgroundColor);
  const box = async (el: typeof sure) => (await el.boundingBox())!;
  const now = await box(page.locator(".now"));
  const [a, b] = [await box(sure), await box(asks)];
  expect(Math.abs(a.x + a.width - b.x)).toBeLessThan(1.5);
  expect(Math.abs(b.x - (now.x + now.width / 2))).toBeLessThan(3);
  await expect(asks).toHaveAttribute("title", "From 1 July 2023 on it is not sure that it still applied");
  const ground = (look: string) => page.evaluate((l) => {
    const el = document.querySelector(".rule")!.appendChild(document.createElement("i"));
    el.style.backgroundColor = `var(--${l}-ground)`;
    const own = getComputedStyle(el).backgroundColor;
    el.remove();
    return own;
  }, look);
  // it has it on every date, and the part before has never the colour of what came after it
  for (const [on, before] of [["2023-10-31", "doubt"], ["2023-11-01", "doubt"], ["2025-12-31", "doubt"], ["2026-01-01", "off"]] as const) {
    await page.evaluate((d) => (location.hash = `#date=${d}&rule=rbi:nt:12407`), on);
    await expect(sure).toHaveAttribute("data-look", before);
    await expect(asks).toHaveAttribute("data-look", "doubt");
    expect(await colour(asks), on).toBe(await ground("doubt"));
  }
  // an earlier edition from the day of the next: the part before it keeps the look that it had then
  await open(page, "doubt", "#date=2012-01-01&rule=rbi:ref:RBI/2010-11/902");
  await expect(life).toHaveAttribute("data-look", "edition");
  await expect(asks).toHaveAttribute("data-look", "edition");
  await expect(sure).toHaveAttribute("data-look", "doubt");
  // of one that held to its last day the line is in one piece
  await open(page, "small", "#date=2025-11-27&rule=rbi:nt:12848");
  await expect(life.locator(".bar")).toHaveCount(1);
  await expect(life.locator(".bar")).toHaveAttribute("data-look", "on");
});

test("a circular without a number is not said to be known by it", async ({ page }) => {
  const data = await dataOf("small");
  const bare = [...data.stubs.values()].find((s) => s.ref === null)!;
  await open(page, "small", `#rule=${bare.id}`);
  await expect(page.locator("#rule-name")).toHaveText(/^A circular of .* \(number not known\)$/);
  await expect(page.locator(".rule")).toContainText("Its own page is not in here.");
  expect(await page.locator(".rule").innerText()).not.toMatch(/by its number/);
});

test("a card shows every number by which its rule is found", async ({ page }) => {
  const data = await dataOf("doubt");
  const all = [...data.docs.keys(), ...data.stubs.keys()].filter((id) => numbersOf(data, id).given.length > 0);
  expect(all).toHaveLength(2); // one that has no other number, and one that has
  for (const id of all) {
    await open(page, "doubt", `#rule=${id}`);
    const shown = `${await page.locator("#rule-name").innerText()} ${await page.locator(".numbers").innerText()}`;
    for (const number of [...numbersOf(data, id).own, ...numbersOf(data, id).given]) expect(shown).toContain(number);
  }
});

test("the day of an update is not called that of the issue", async ({ page }) => {
  await open(page, "small", "#rule=rbi:nt:12550");
  await expect(page.locator(".numbers")).toContainText("Updated 5 May 2025");
  await open(page, "small", "#rule=rbi:nt:12407");
  await expect(page.locator(".numbers")).toContainText("Issued 1 November 2022");
});

test("the sign of the status stands beside its words, on the smallest phone too", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  for (const site of ["small", "doubt"] as const) {
    for (const [id, look] of await looks(site)) {
      await open(page, site, `#rule=${id}`);
      const [sign, words] = await Promise.all([".verdict .sign", ".verdict strong"].map((s) => page.locator(s).boundingBox()));
      expect(words!.x, look).toBeGreaterThan(sign!.x + sign!.width);
      expect(Math.abs(words!.y - sign!.y), look).toBeLessThan(8);
    }
  }
});

test("a rule in force after the day on which RBI's site was read says so on its own card", async ({ page }) => {
  await open(page, "small", "#date=2026-12-22&rule=rbi:md:12951");
  await expect(page.locator(".rule-state")).toHaveAttribute("data-look", "on");
  await expect(page.locator(".rule-state")).not.toContainText("22 December 2026. What");
  await slider(page).press("ArrowRight");
  await expect(page.locator(".rule-state")).toContainText("This is what RBI's site said on 22 December 2026. What it has published since is not in here.");
});

test("the day on which RBI's site was read is not shown as the end of a rule", async ({ page }) => {
  await open(page, "small", "#date=2026-12-21&rule=rbi:nt:12711");
  await expect(page.locator('.life[data-role="self"] .life-days')).toHaveText(/ – by 22 Dec 2026$/);
  await expect(page.getByRole("button", { name: /^Next change/ })).toContainText("1 Apr 2027");
  await slider(page).press("ArrowRight");
  await expect(page.locator("#day-note")).toHaveText(
    "RBI's site, read on this day, names 7 circulars as ended, but not when.");
});

test("a notice that withdraws many says how many, with the numbers that the chart has", async ({ page }) => {
  await open(page, "small", "#rule=rbi:nt:13170");
  await expect(page.locator(".part", { hasText: "What it replaced" })).toContainText(
    "It withdrew 9,445 circulars by RBI's own count, which are 8 here, as those on one page count once: " +
      "7 from 28 November 2025 and 1 from 1 January 2026. It does not say which rule took the place of which.");
});

test("an update by RBI of which nothing more is known is said on every date, and stands among the amendments", async ({ page }) => {
  await open(page, "small", "#date=2025-11-27&rule=rbi:md:12957");
  const state = page.locator(".rule-state");
  for (const go of [/withdrawn/, /^Today/]) {
    await expect(state).toContainText("RBI last updated this text on 15 July 2026. What changed isn't known here");
    await page.getByRole("button", { name: go }).click();
  }
  await expect(state).toContainText("RBI last updated this text on 15 July 2026. What changed isn't known here.");
  await expect(page.locator(".amendments li").first()).toHaveText("15 Jul 2026RBI updated this text. What changed isn't known here.");
  await expect(page.locator('.life[data-role="self"] .amended[data-day="2026-07-15"]')).toHaveAttribute("title", "Updated by RBI on 15 July 2026");
  await page.evaluate(() => (location.hash = "#date=2026-07-15"));
  await expect(page.locator("#day-note")).toHaveText("RBI updates the text of 1 rule held here: what changed isn't known.");
});

for (const [what, size] of [["a wide page", { width: 1280, height: 860 }], ["a phone", { width: 390, height: 844 }]] as const) {
  test(`the date can be asked about at the answer, which stays where it is: ${what}`, async ({ page }) => {
    await page.setViewportSize(size);
    await open(page, "small", "#rule=rbi:nt:12848");
    const field = page.getByLabel("On another date");
    const state = page.locator(".rule-state");
    await field.scrollIntoViewIfNeeded();
    await expect(field).toHaveValue(TODAY);
    const top = async () => (await field.boundingBox())!.y;
    let before = await top();
    for (const [on, look, shown] of [
      ["2025-11-27", "on", "27 November 2025: In force"], ["2025-11-28", "off", "28 November 2025: No longer in force"],
      ["2025-05-07", "later", "7 May 2025: Not yet in force"],
    ] as const) {
      await field.fill(on);
      await expect(state).toHaveAttribute("data-look", look);
      await expect(state.locator(".verdict")).toHaveText(`On ${shown.replace(": ", ":")}`);
      // it is said, and nothing else is
      await expect(page.locator("#rule > [role=status]")).toHaveText(`Digital Lending Directions, 2025 on ${shown}.`);
      await expect(page.locator(".when .hidden[role=status]")).toHaveText(/^25 December 2026: /);
      await expect(page).toHaveURL(new RegExp(`#date=${on}&rule=rbi:nt:12848$`));
      const now = await top();
      expect(Math.abs(now - before), on).toBeLessThan(1.5); // a browser may scroll by whole pixels only
      before = now;
      await expect(state).toBeInViewport();
      await expect(field).toBeFocused();
      await expect(day(page)).toContainText(shown.split(":")[0]!);
    }
    // a day that the page doesn't have changes nothing
    await field.fill("1901-01-01");
    await expect(day(page)).toHaveText("7 May 2025");
    // and the field goes along with the date above
    await page.getByRole("button", { name: /^Today/ }).click();
    await expect(field).toHaveValue(TODAY);
  });
}
