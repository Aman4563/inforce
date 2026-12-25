import { type Page, test as base, expect } from "@playwright/test";
import { type Data, readData } from "../../src/shared/bundle.ts";
import { Changes } from "../../src/shared/changes.ts";
import { dayLines, plain } from "../../src/shared/words.ts";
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

/** Every day of which the page has something to say, and one of which it has nothing. */
export async function daysOf(site: Site): Promise<string[]> {
  const changes = new Changes(await dataOf(site));
  return [TODAY, ...changes.days.filter((d) => !/^Nothing/.test(plain(dayLines(changes.on(d))[0]!)))];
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

/** The words that do not fit their place, so that a part of them can't be read. */
export function cut(page: Page): Promise<string[]> {
  return page.evaluate(() => [...document.querySelectorAll<HTMLElement>("body *")]
    .filter((e) => e.clientWidth > 1 && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === "hidden")
    .map((e) => `${e.className}: ${e.textContent!.trim().slice(0, 40)}`));
}

export type Colour = [red: number, green: number, blue: number];
export interface Box { x: number; y: number; width: number; height: number }

/** The colour that most of a part of the page is drawn in, whatever it was asked to be. */
export async function ground(page: Page, clip: Box): Promise<Colour> {
  const picture = [...(await page.screenshot({ clip }))];
  return page.evaluate(async (bytes) => {
    const image = await createImageBitmap(new Blob([new Uint8Array(bytes)], { type: "image/png" }));
    const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height });
    const pen = canvas.getContext("2d")!;
    pen.drawImage(image, 0, 0);
    const { data } = pen.getImageData(0, 0, image.width, image.height);
    const seen = new Map<string, number>();
    for (let i = 0; i < data.length; i += 4) {
      const colour = [data[i], data[i + 1], data[i + 2]].join();
      seen.set(colour, (seen.get(colour) ?? 0) + 1);
    }
    return [...seen].sort((a, b) => b[1] - a[1])[0]![0].split(",").map(Number) as [number, number, number];
  }, picture);
}

/** From 1, no difference, to 21, black on white: the contrast ratio of WCAG 2. */
export function contrast(a: Colour, b: Colour): number {
  const light = (c: Colour) => {
    const [r, g, b] = c.map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4)) as Colour;
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const [dark, bright] = [light(a), light(b)].sort((x, y) => x - y) as [number, number];
  return (bright + 0.05) / (dark + 0.05);
}

export const slider = (page: Page) => page.getByRole("slider", { name: "Date" });
export const day = (page: Page) => page.locator("#day");
/** The tile of a rule, by its id. */
export async function tile(page: Page, site: Site, id: string) {
  const data = await dataOf(site);
  const docs = [...data.docs.values()].sort((a, b) => (a.issued > b.issued || (a.issued === b.issued && a.id < b.id) ? -1 : 1));
  return page.locator(".tiles > li:has(button)").nth(docs.findIndex((d) => d.id === id));
}
