// Changes that a plain search gets wrong, each on the day before and on the day. Used with the cut
// pages of the repository; those of `held` rules with the whole of the data too, where it is.
import type { Page } from "@playwright/test";
import type { Site } from "./sites.ts";
import { expect, open } from "./shared.ts";

export interface Case {
  what: string;
  rule: string;
  /** The set of cut pages that has it. */
  site: Site;
  /** Is it among the app's own data? */
  held: boolean;
  days: [string, string];
  look: [string, string];
  label: [string, string];
  /** What the page says on each of the days, besides. */
  says: [RegExp, RegExp];
}

export const CASES: Case[] = [
  {
    what: "an amendment that is not in force yet",
    rule: "rbi:md:12951", site: "small", held: true, days: ["2027-03-31", "2027-04-01"],
    look: ["on", "part"], label: ["In force", "In force, changed since the text we read"],
    says: [/In force since 28 November 2025\./, /From 1 April 2027, RBI\/2026-27\/306 replaces paragraphs 26 and 27\./],
  },
  {
    what: "new Directions that take the place of withdrawn ones",
    rule: "rbi:md:12957", site: "small", held: true, days: ["2025-11-27", "2025-11-28"],
    look: ["later", "on"], label: ["Not yet in force", "In force"],
    says: [/Begins on 28 November 2025\./, /In force since 28 November 2025\./],
  },
  {
    what: "the same, with a paragraph changed since",
    rule: "rbi:md:12965", site: "doubt", held: true, days: ["2025-11-27", "2025-11-28"],
    look: ["later", "on"], label: ["Not yet in force", "In force"],
    says: [/Begins on 28 November 2025\./, /RBI last updated its text on 1 July 2026\. What it said on 28 November 2025 may differ\./],
  },
  {
    what: "Directions that are withdrawn, their content carried forward",
    rule: "rbi:nt:12848", site: "small", held: true, days: ["2025-11-27", "2025-11-28"],
    look: ["on", "off"], label: ["In force", "No longer in force"],
    says: [/In force since 8 May 2025\. ?It ends .* A newer rule may have taken its place before that day\./, /Withdrawn from 28 November 2025 by RBI\/2025-26\/100\./],
  },
  {
    what: "the notice that withdraws thousands at once",
    rule: "rbi:nt:13170", site: "small", held: true, days: ["2025-11-27", "2025-11-28"],
    look: ["later", "on"], label: ["Not yet in force", "In force"],
    says: [/Begins on 28 November 2025\./, /In force since 28 November 2025\./],
  },
  {
    what: "Directions that say what they replace",
    rule: "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21", site: "small", held: false, days: ["2025-03-31", "2025-04-01"],
    look: ["unknown", "off"], label: ["Not known", "No longer in force"],
    says: [/We know it only because other documents name it\./, /Replaced from 1 April 2025 at the latest, by RBI\/FIDD\/2024-25\/128\./],
  },
  {
    what: "a rule that another one repeals",
    rule: "rbi:md:12765", site: "small", held: false, days: ["2026-12-03", "2026-12-04"],
    look: ["unknown", "off"], label: ["Not known", "No longer in force"],
    says: [/It ends on 4 December 2026 at the latest, repealed by RBI\/2026-27\/325\./, /Repealed from 4 December 2026 at the latest, by RBI\/2026-27\/325\./],
  },
];

export async function check(page: Page, site: Site, c: Case): Promise<void> {
  await open(page, site, `#date=${c.days[0]}&rule=${c.rule}`);
  const state = page.locator(".rule-state");
  for (const i of [0, 1] as const) {
    if (i === 1) await page.getByRole("slider", { name: "Date" }).press("ArrowRight");
    await expect(state).toHaveAttribute("data-look", c.look[i]);
    await expect(state.locator("strong")).toHaveText(c.label[i]);
    await expect(state).toContainText(c.says[i]);
    await expect(state.locator("use")).toHaveAttribute("href", `#sign-${c.look[i]}`);
  }
}
