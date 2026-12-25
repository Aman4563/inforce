// One rule: what holds on the date and why, what replaced it, and each amendment.
import { CASES, check } from "./cases.ts";
import { see } from "../../src/shared/look.ts";
import type { Site } from "./sites.ts";
import { TODAY, dataOf, expect, open, slider, test, tile } from "./shared.ts";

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
  await expect(own.locator("button")).toHaveAttribute("aria-label", "Securitisation Transactions Directions, 2025: In force, changed in part");
});

test("what replaced it, and what it replaced, can be opened", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28&rule=rbi:nt:12848");
  const after = page.locator(".part", { hasText: "What replaced it" });
  await expect(after).toContainText("Credit Facilities Directions, 2025");
  await expect(after).toContainText("replaced it from 28 November 2025");
  await expect(after.locator(".sign")).toHaveAttribute("data-look", "on");
  await page.getByRole("button", { name: /The day before/ }).click();
  await expect(after.locator(".sign")).toHaveAttribute("data-look", "later");
  await after.getByRole("button").click();
  await expect(page.locator("#rule-name")).toHaveText("Credit Facilities Directions, 2025");
  await expect(page.locator(".part", { hasText: "What it replaced" })).toContainText("Digital Lending Directions, 2025");
});

test("where RBI names nothing in its place, nothing is guessed", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28&rule=rbi:nt:12836");
  await expect(page.locator(".part", { hasText: "What replaced it" })).toContainText("We found no rule that RBI names in its place, and we don't guess.");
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

test("a circular without a number is not said to be known by it", async ({ page }) => {
  const data = await dataOf("small");
  const bare = [...data.stubs.values()].find((s) => s.ref === null)!;
  await open(page, "small", `#rule=${bare.id}`);
  await expect(page.locator("#rule-name")).toHaveText(/^A circular of .* \(number not known\)$/);
  await expect(page.locator(".rule")).toContainText("Its own page is not in here.");
  expect(await page.locator(".rule").innerText()).not.toMatch(/by its number/);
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
    "RBI's site, read on this day, names 5 rules known by number as ended, but not when.");
});
