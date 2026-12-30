// The date, and every way to move it.
import type { Locator, Page } from "@playwright/test";
import { TODAY, day, daysOf, expect, open, places, slider, test } from "./shared.ts";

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

/** Types a day into a date field with the keys, in the order that its parts have in this browser. */
async function type(page: Page, field: Locator, [d, m, y]: [string, string, string]): Promise<void> {
  const safari = page.context().browser()!.browserType().name() === "webkit"; // there a full part doesn't lead on to the next
  const keys = async (parts: string[]) => {
    await field.focus();
    await field.press("Home").catch(() => {});
    for (const [n, part] of parts.entries()) {
      if (safari && n > 0) await page.keyboard.press("ArrowRight");
      await page.keyboard.type(part, { delay: 30 });
    }
  };
  await field.fill("2025-11-20");
  await keys(["01", "12", "2025"]);
  const dayFirst = (await field.inputValue()) === "2025-12-01";
  await field.fill("2025-11-20");
  await field.blur();
  await keys(dayFirst ? [d, m, y] : [m, d, y]);
}

for (const [where, id, shows] of [["chart", "date", "page"], ["card", "rule-date", "card"]] as const) {
  test(`the field of the ${where} says so if a day is out of reach or doesn't exist, and nothing else moves`, async ({ page }) => {
    await open(page, "small", "#date=2025-11-28&rule=rbi:nt:12848");
    const [field, said] = [page.locator(`#${id}`), page.locator(`#${id}-said`)];
    const state = page.locator(".rule-state");
    const wrong = async (text: string, on: string) => {
      await expect(said).toHaveText(`${text} The ${shows} still shows ${on}.`);
      await expect(field).toHaveAttribute("aria-invalid", "true");
      await expect(day(page)).toHaveText(on);
      await expect(state).toContainText(`On ${on}:`);
    };
    const right = async (on: string) => {
      await expect(said).toBeEmpty();
      await expect(field).not.toHaveAttribute("aria-invalid");
      await expect(day(page)).toHaveText(on);
      await expect(state).toContainText(`On ${on}:`);
    };
    await expect(field).toHaveAttribute("aria-describedby", `${id}-said`);
    await right("28 November 2025");
    for (const far of ["2150-01-01", "1890-01-01"]) {
      await field.fill(far);
      await wrong("This page goes from 4 January 2019 to 2 July 2027.", "28 November 2025");
      await expect(page).toHaveURL(/#date=2025-11-28&rule=rbi:nt:12848$/);
    }
    await field.fill("2025-11-27");
    await right("27 November 2025");
    await type(page, field, ["30", "02", "2025"]);
    await expect(said).toContainText("There is no such day");
    // The last day on the way that there is. With the day typed first it is the 30th of November. With the month
    // first it is the 20th of February in Firefox, which waits for all of the 30, and the 3rd in Chromium, which
    // doesn't. Safari takes no day before the rest.
    const last = (await day(page).textContent())!;
    expect(["30 November 2025", "20 February 2025", "3 February 2025", "20 November 2025"]).toContain(last);
    await wrong("There is no such day, or a part of it is missing.", last);
    // another way to a date takes it back
    await slider(page).press("ArrowRight");
    await expect(day(page)).not.toHaveText(last);
    await right((await day(page).textContent())!);
    await expect(field).toHaveValue(/^2025-/);
  });
}

test("the field says nothing of a day while it is typed, and at once if it is left unfinished", async ({ page }) => {
  await open(page, "small", "#rule=rbi:nt:12848");
  const [field, said] = [page.locator("#rule-date"), page.locator("#rule-date-said")];
  await said.evaluate((el) => {
    const all: string[] = [];
    Object.assign(window, { all });
    new MutationObserver(() => el.textContent !== "" && all.push(el.textContent!)).observe(el, { childList: true, characterData: true, subtree: true });
  });
  await type(page, field, ["26", "11", "2025"]); // over the years 2, 20 and 202
  await expect(day(page)).toHaveText("26 November 2025");
  expect(await page.evaluate(() => (window as unknown as { all: string[] }).all)).toEqual([]);
  await field.fill("2150-01-01");
  await field.blur();
  expect(await said.textContent()).toContain("This page goes from");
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
    await expect(own).toHaveAttribute("aria-valuetext", new RegExp(`^${shown}: \\d+ circulars? not yet withdrawn, \\d+ not known$`));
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
  await go.getByRole("button", { name: /Before the big change/ }).click();
  await expect(day(page)).toHaveText("27 November 2025");
  // with the keyboard, as Safari on a Mac gives a button no focus for a click: it says another day then, and keeps the focus
  await go.getByRole("button", { name: /Next change/ }).focus();
  await page.keyboard.press("Enter");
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
  await expect(page.locator("#day-note")).toHaveText(
    "RBI withdraws 9,445 circulars by its own count, and 7 by ours. Of the rules held here, 4 begin and 1 ends.");
  await expect(page.locator("#as-of")).toHaveText("As RBI's site had it on 22 December 2026. What RBI has published since is not in here.");
  await page.getByRole("button", { name: /^Today/ }).click();
  await expect(page.locator("#day-note")).toHaveText("Nothing that we know of changes on this day.");
  await expect(page.locator("#as-of")).toHaveText("As RBI's site had it on 22 December 2026. What RBI has published since is not in here.");
});

test("a screen reader hears what a button did", async ({ page }) => {
  await open(page, "small");
  await page.getByRole("button", { name: /withdrawn/ }).click();
  await expect(page.locator(".when .hidden[role=status]")).toHaveText(/^28 November 2025: \d+ circulars not yet withdrawn, \d+ not known\.$/);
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
  await page.addInitScript(() => {
    for (const type of ["popstate", "hashchange"]) addEventListener(type, (e) => e.stopImmediatePropagation(), { once: true });
  });
  await open(page, "small", "#date=2025-11-28");
  await page.evaluate(() => (location.hash = "#date=2025-11-27&rule=rbi:nt:12848"));
  await expect(day(page)).toHaveText("28 November 2025");
  await slider(page).press("ArrowRight");
  await expect(page).toHaveURL(/#date=2025-11-27&rule=rbi:nt:12848$/);
  await expect(day(page)).toHaveText("27 November 2025");
  await expect(page.locator("#rule-name")).toHaveText("Digital Lending Directions, 2025");
});

test("an address that asks for a date or rule that isn't here says so, and shows today and another rule", async ({ page }) => {
  const date = "The address asks for a date that this page doesn't have: it goes from 4 January 2019 to 2 July 2027. You see today.";
  const rule = "The address asks for a rule that is not in here. You see another one.";
  const odd = page.locator("#odd");
  const first = "Securitisation Transactions Directions, 2025";
  for (const [hash, says] of [
    ["#date=2026-02-30", date], ["#date=1066-10-14", date], ["#date=", date], ["#rule=rbi:md:1", rule], ["#rule=", rule],
    ["#date=<b>&rule=%", `${date} ${rule}`], ["#find", ""], ["#x=1", ""], ["", ""],
  ] as const) {
    await page.goto("about:blank");
    await open(page, "small", hash);
    await expect(odd, hash).toHaveText(says);
    await expect(odd, hash).toBeVisible({ visible: says !== "" });
    await expect(day(page), hash).toHaveText("25 December 2026");
    await expect(page.locator("#rule-name"), hash).toHaveText(first);
  }
  // half of it may be here
  await page.evaluate(() => (location.hash = "#date=2025-11-28&rule=rbi:md:1"));
  await expect(odd).toHaveText(rule);
  await expect(day(page)).toHaveText("28 November 2025");
  // while the date is moved it stays, as nothing may jump. A rule that is opened ends it.
  await slider(page).press("ArrowLeft");
  await expect(odd).toHaveText(rule);
  await page.getByRole("searchbox").fill("RBI/2025-26/36");
  await page.locator(".found button").first().click();
  await expect(odd).toBeHidden();
});

test("Back goes to the rule before, on the date that it was seen, and Forward to the next again", async ({ page }) => {
  await open(page, "small", "#date=2025-11-28&rule=rbi:nt:12848");
  const name = page.locator("#rule-name");
  const steps = () => page.evaluate(() => history.length);
  const before = await steps();
  await slider(page).press("ArrowLeft");
  await expect(page).toHaveURL(/#date=2025-11-27&rule=rbi:nt:12848$/);
  expect(await steps()).toBe(before); // moving the date is no step of its own
  await page.locator(".part", { hasText: "What replaced it" }).getByRole("button").first().click();
  await expect(name).toHaveText("Credit Facilities Directions, 2025");
  await expect(name).toBeFocused();
  await page.getByLabel("On another date").fill("2027-04-01");
  await expect(day(page)).toHaveText("1 April 2027");
  expect(await steps()).toBe(before + 1);
  await page.goBack();
  await expect(name).toHaveText("Digital Lending Directions, 2025");
  await expect(day(page)).toHaveText("27 November 2025");
  await expect(page.locator(".tiles [aria-current]")).toHaveAttribute("aria-label", /^Digital Lending Directions, 2025: In force$/);
  await page.goForward();
  await expect(name).toHaveText("Credit Facilities Directions, 2025");
  await expect(day(page)).toHaveText("1 April 2027");
  expect(await steps()).toBe(before + 1);
});

test("Back to the page as it first was shows today and the first rule", async ({ page }) => {
  await open(page, "small");
  const name = page.locator("#rule-name");
  const first = (await name.textContent())!;
  await page.getByRole("searchbox").fill("RBI/2025-26/36");
  await page.locator(".found button").first().click();
  await expect(name).toHaveText("Digital Lending Directions, 2025");
  await page.goBack();
  await expect(name).toHaveText(first);
  await expect(day(page)).toHaveText("25 December 2026");
  await expect(page.getByRole("searchbox")).toHaveValue("RBI/2025-26/36");
});

for (const [what, width] of [["wide", 1280], ["on a phone", 390]] as const) {
  test(`data older than a month are named right below the date, ${what}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    const asOf = page.locator("#as-of");
    await page.clock.setFixedTime(new Date("2027-01-21T06:00:00Z")); // thirty days
    await open(page, "small");
    await expect(asOf).toHaveText(width > 720 ? "As RBI's site had it on 22 December 2026. What RBI has published since is not in here."
      : "RBI's site as of 22 December 2026, not later.");
    // the next day comes while the page is open
    await page.clock.setFixedTime(new Date("2027-01-22T06:00:00Z"));
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    const old = (days: number) =>
      `These data are ${days} days old: this is what RBI's site said on 22 December 2026. What it has published since is not in here.`;
    await expect(asOf).toHaveText(old(31));
    await page.clock.setFixedTime(new Date("2027-06-25T06:00:00Z"));
    await page.reload();
    await expect(asOf).toHaveText(old(185));
    // in the colour of an open question, as its sign has it
    await expect(asOf).toHaveCSS("color", await asOf.locator(".sign").evaluate((sign) => getComputedStyle(sign).color));
    await expect(asOf.locator(".sign")).toHaveAttribute("data-look", "doubt");
    const box = async (of: string) => (await page.locator(of).boundingBox())!;
    const [date, own, plot] = [await box("#day"), await box("#as-of"), await box(".plot")];
    expect(own.y - date.y - date.height).toBeLessThan(40);
    expect(own.y + own.height).toBeLessThan(plot.y);
    // nor does the page move with the date then
    expect(await places(page, await daysOf("small"))).toHaveLength(1);
  });
}

test("the numbers of the chart are in a table too", async ({ page }) => {
  await open(page, "small");
  await page.getByText("These numbers as a table").click();
  const row = (on: string) => page.locator(".chart tbody tr", { has: page.getByRole("rowheader", { name: on, exact: true }) });
  await expect(row("27 November 2025")).toHaveCount(1);
  await expect(page.getByRole("group", { name: "Circulars not yet withdrawn, as a table" })).toBeVisible();
  await expect(page.locator(".chart thead th")).toHaveText(["On", "Not yet withdrawn", "Not known"]);
  const before = await row("27 November 2025").locator("td").allTextContents();
  await slider(page).press("Home");
  await page.getByRole("button", { name: /Before the big change/ }).click();
  await expect(slider(page)).toHaveAttribute("aria-valuetext", `27 November 2025: ${before[0]} circulars not yet withdrawn, ${before[1]} not known`);
});

