// The date, and every way to move it.
import type { Page } from "@playwright/test";
import { TODAY, day, expect, open, slider, test } from "./shared.ts";

/** The place of the line, and of the plot it stands in. */
async function line(page: Page) {
  const [plot, handle] = [await page.locator(".plot").boundingBox(), await page.locator(".handle").boundingBox()];
  return { x: handle!.x + handle!.width / 2, y: plot!.y + plot!.height / 2, plot: plot! };
}

test("it is today in India, whatever the clock of the visitor says", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-31T18:29:00Z")); // 23:59 in India
  await open(page, "small");
  await expect(day(page)).toHaveText("31 December 2026");
  await page.clock.setFixedTime(new Date("2026-12-31T18:31:00Z"));
  await page.reload();
  await expect(day(page)).toHaveText("1 January 2027");
});

test("a page left open goes on with the new day, unless another date was chosen", async ({ page }) => {
  await open(page, "small");
  const next = async (at: string) => {
    await page.clock.setFixedTime(new Date(at));
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  };
  await next("2026-12-26T03:00:00Z");
  await expect(day(page)).toHaveText("26 December 2026");
  await slider(page).press("ArrowLeft");
  await expect(day(page)).toHaveText("25 December 2026");
  await next("2026-12-27T03:00:00Z");
  await expect(page.getByRole("button", { name: /^Today/ })).toContainText("27 Dec 2026");
  await expect(day(page)).toHaveText("25 December 2026");
});

test("the keys move it by a day, by 30 days, and to the ends", async ({ page }) => {
  await open(page, "small");
  const own = slider(page);
  await own.focus();
  for (const [key, shown] of [
    ["ArrowLeft", "24 December 2026"], ["ArrowRight", "25 December 2026"], ["ArrowUp", "26 December 2026"],
    ["ArrowDown", "25 December 2026"], ["PageDown", "25 November 2026"], ["PageUp", "25 December 2026"],
    ["End", "2 July 2027"], ["ArrowRight", "2 July 2027"], ["Home", "4 January 2019"], ["ArrowLeft", "4 January 2019"],
  ] as const) {
    await page.keyboard.press(key);
    await expect(day(page), key).toHaveText(shown);
    await expect(own).toHaveAttribute("aria-valuetext", new RegExp(`^${shown}: \\d+ circulars? in force, \\d+ not known$`));
  }
  await expect(own).toBeFocused();
});

test("the mouse drags it over the day of the big change, and lets it go there", async ({ page }) => {
  await open(page, "small");
  const { x, y, plot } = await line(page);
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 40, y, { steps: 5 });
  await expect(day(page)).not.toHaveText("25 December 2026");
  const seen = new Set<string>();
  for (let to = x - 40; to > plot.x + plot.width * 0.42; to -= 4) {
    await page.mouse.move(to, y);
    await page.evaluate(() => new Promise(requestAnimationFrame));
    seen.add((await day(page).textContent())!);
  }
  // a pixel is more than a day wide, and still both days of the change can be had
  expect([...seen]).toEqual(expect.arrayContaining(["28 November 2025", "27 November 2025"]));
  await page.mouse.up();
  const rest = await day(page).textContent();
  await page.mouse.move(x, y);
  await expect(day(page)).toHaveText(rest!);
});

test("a click on the chart moves the line there", async ({ page }) => {
  await open(page, "small");
  const { plot, y } = await line(page);
  await page.mouse.click(plot.x + 4, y);
  await expect(day(page)).toHaveText(/ 2019$/);
  const { x } = await line(page);
  expect(Math.abs(x - plot.x - 4)).toBeLessThan(3);
});

test("the days to go to, and any other", async ({ page }) => {
  await open(page, "small");
  const go = page.getByRole("group", { name: "Go to a day" });
  await go.getByRole("button", { name: /withdrawn/ }).click();
  await expect(day(page)).toHaveText("28 November 2025");
  await expect(go.getByRole("button", { name: /withdrawn/ })).toHaveAttribute("aria-pressed", "true");
  await go.getByRole("button", { name: /The day before/ }).click();
  await expect(day(page)).toHaveText("27 November 2025");
  await go.getByRole("button", { name: /Next change/ }).click();
  await expect(day(page)).toHaveText("28 November 2025");
  await expect(go.getByRole("button", { name: /Next change/ })).toContainText("1 Jan 2026");
  await expect(go.getByRole("button", { name: /Next change/ })).toBeFocused();
  await go.getByLabel("Any date").fill("2027-04-01");
  await expect(day(page)).toHaveText("1 April 2027");
  await go.getByRole("button", { name: /^Today/ }).click();
  await expect(day(page)).toHaveText("25 December 2026");
  await expect(go.getByLabel("Any date")).toHaveValue(TODAY);
});

test("what the day brings is said below the date, and from which day the page knows", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28");
  await expect(page.locator("#day-note")).toHaveText("RBI withdraws 7 circulars. Of the rules held here, 4 begin and 1 ends.");
  await expect(page.locator("#as-of")).toHaveText("As RBI's site had it on 22 December 2026. What RBI has published since is not in here.");
  await page.getByRole("button", { name: /^Today/ }).click();
  await expect(page.locator("#day-note")).toHaveText("Nothing that we know of changes on this day.");
  await expect(page.locator("#as-of")).toHaveText("As RBI's site had it on 22 December 2026. What RBI has published since is not in here.");
});

test("a screen reader hears what a button did", async ({ page }) => {
  await open(page, "small");
  await page.getByRole("button", { name: /withdrawn/ }).click();
  await expect(page.locator(".when [role=status]")).toHaveText(/^28 November 2025: \d+ circulars in force, \d+ not known\.$/);
});

test("the address holds the date and the rule, and brings them back", async ({ page }) => {
  await open(page, "small");
  expect(new URL(page.url()).hash).toBe("");
  await page.getByRole("button", { name: /withdrawn/ }).click();
  await expect(page).toHaveURL(/#date=2025-11-28$/);
  await page.getByRole("searchbox").fill("RBI/2025-26/36");
  await page.locator(".found button").first().click();
  await expect(page).toHaveURL(/#date=2025-11-28&rule=rbi:nt:12848$/);
  await page.reload();
  await expect(day(page)).toHaveText("28 November 2025");
  await expect(page.locator("#rule-name")).toHaveText("Digital Lending Directions, 2025");
  await page.evaluate(() => (location.hash = "#date=2027-04-01&rule=rbi:md:12951"));
  await expect(day(page)).toHaveText("1 April 2027");
  await expect(page.locator("#rule-name")).toHaveText("Securitisation Transactions Directions, 2025");
});

test("an address that changes while the page is about to write its own is followed", async ({ page }) => {
  // the browser tells of a new address late: here not at all
  await page.addInitScript(() => addEventListener("hashchange", (e) => e.stopImmediatePropagation(), { once: true }));
  await open(page, "small", "#date=2025-11-28");
  await page.evaluate(() => (location.hash = "#date=2025-11-27&rule=rbi:nt:12848"));
  await expect(day(page)).toHaveText("28 November 2025");
  await slider(page).press("ArrowRight");
  await expect(page).toHaveURL(/#date=2025-11-27&rule=rbi:nt:12848$/);
  await expect(day(page)).toHaveText("27 November 2025");
  await expect(page.locator("#rule-name")).toHaveText("Digital Lending Directions, 2025");
});

test("an address with nonsense in it is as good as none", async ({ page }) => {
  for (const hash of ["#date=2026-02-30", "#date=1066-10-14", "#rule=rbi:md:1", "#date=<b>&rule=%", "#find"]) {
    await page.goto("about:blank");
    await open(page, "small", hash);
    await expect(day(page), hash).toHaveText("25 December 2026");
  }
});

test("the numbers of the chart are in a table too", async ({ page }) => {
  await open(page, "small");
  await page.getByText("These numbers as a table").click();
  const row = (on: string) => page.locator(".chart tbody tr", { has: page.getByRole("rowheader", { name: on, exact: true }) });
  await expect(row("27 November 2025")).toHaveCount(1);
  const before = await row("27 November 2025").locator("td").allTextContents();
  await slider(page).press("Home");
  await page.getByRole("button", { name: /The day before/ }).click();
  await expect(slider(page)).toHaveAttribute("aria-valuetext", `27 November 2025: ${before[0]} circulars in force, ${before[1]} not known`);
});

