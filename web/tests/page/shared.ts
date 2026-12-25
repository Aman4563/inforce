import { type Page, test as base, expect } from "@playwright/test";
import { type Data, readData } from "../../src/shared/bundle.ts";
import { Changes } from "../../src/shared/changes.ts";
import { folderReader, made } from "../unit/shared.ts";
import { type Site, address } from "./sites.ts";

export { expect };

/** The day it is in the tests, in India. */
export const TODAY = "2026-12-25";
export const NOW = new Date(`${TODAY}T06:00:00Z`);

/** Every test fails if the page says something in the console, or asks anyone but its own site. */
export const test = base.extend<{ mayFail: boolean; ownClock: boolean; calm: void }>({
  mayFail: [false, { option: true }],
  /** Leaves the browser its own clock, for a test that measures time. */
  ownClock: [false, { option: true }],
  calm: [
    async ({ page, mayFail, ownClock }, use) => {
      const trouble: string[] = [];
      const own = new Set<string>();
      page.on("console", (m) => ["error", "warning"].includes(m.type()) && trouble.push(m.text()));
      page.on("pageerror", (e) => trouble.push(String(e)));
      page.on("request", (r) => {
        const { origin } = new URL(r.url());
        if (r.isNavigationRequest()) own.add(origin);
        else if (!own.has(origin)) trouble.push(`asked ${r.url()}`);
      });
      if (!ownClock) await page.clock.setFixedTime(NOW);
      await use();
      if (!mayFail) expect(trouble).toEqual([]);
    },
    { auto: true },
  ],
});

export async function open(page: Page, site: Site, hash = ""): Promise<void> {
  await page.goto(address(site) + hash);
  await expect(page.locator("#app")).not.toHaveAttribute("aria-busy", "true");
  await expect(page.locator("#rule-name")).toBeAttached();
}

/** The same data files as the page has, read with the module that the unit tests hold to Python. */
const read = new Map<Site, Promise<Data>>();
export function dataOf(site: Site): Promise<Data> {
  if (!read.has(site)) {
    const { bundle, python } = made(site)!;
    read.set(site, readData(folderReader(bundle), python.index_hash));
  }
  return read.get(site)!;
}

/** Every day on which something that the page shows changes, and one on which nothing does. */
export async function daysOf(site: Site): Promise<string[]> {
  return [TODAY, ...new Changes(await dataOf(site)).after("0001-01-01", 1e6).map((d) => d.day)];
}

/** Goes to each day in turn, and gives every place that the chart, the tiles and what follows them
 * were at. */
export async function places(page: Page, days: string[]): Promise<string[]> {
  return page.evaluate(async (all) => {
    const seen = new Map<string, string>();
    for (const on of all) {
      const heard = new Promise((r) => addEventListener("hashchange", r, { once: true }));
      if (location.hash === `#date=${on}`) continue;
      location.hash = `#date=${on}`;
      await heard;
      const at = [".plot", ".tiles", "#find"].map((s) => `${s} ${Math.round(document.querySelector(s)!.getBoundingClientRect().top + scrollY)}`).join(", ");
      if (!seen.has(at)) seen.set(at, on);
    }
    return [...seen].map(([at, on]) => `${at} on ${on}`);
  }, days);
}

export const slider = (page: Page) => page.getByRole("slider", { name: "Date" });
export const day = (page: Page) => page.locator("#day");
/** The tile of a rule, by its id. */
export async function tile(page: Page, site: Site, id: string) {
  const data = await dataOf(site);
  const docs = [...data.docs.values()].sort((a, b) => (a.issued > b.issued || (a.issued === b.issued && a.id < b.id) ? -1 : 1));
  return page.locator(".tiles > li:has(button)").nth(docs.findIndex((d) => d.id === id));
}
