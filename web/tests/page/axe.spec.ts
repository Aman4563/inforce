// What a program can find of barriers, in both colours, on a phone and on a wide screen.
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { address } from "./sites.ts";
import { expect, open, test } from "./shared.ts";

async function barriers(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  return violations.map((v) => `${v.impact} ${v.id}: ${v.nodes.slice(0, 4).map((n) => n.target.join(" ")).join(" | ")}`);
}

for (const scheme of ["light", "dark"] as const) {
  for (const [name, width] of [["a phone", 390], ["a wide screen", 1440]] as const) {
    test(`no barrier on ${name}, ${scheme}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
      await page.setViewportSize({ width, height: 900 });
      await open(page, "small");
      expect(await barriers(page)).toEqual([]);
      // with all that can be opened, on the day of the big change
      await page.getByRole("button", { name: /withdrawn/ }).click();
      for (const summary of await page.locator("summary").all()) await summary.click();
      await page.getByRole("searchbox").fill("directions");
      await page.locator(".found button").first().click();
      expect(await barriers(page)).toEqual([]);
      // with days that don't exist here, and with a card folded away
      for (const id of ["date", "rule-date"]) {
        await page.locator(`#${id}`).fill("2150-01-01");
        await expect(page.locator(`#${id}-said`)).not.toBeEmpty();
      }
      expect(await barriers(page)).toEqual([]);
      await page.getByRole("searchbox").fill("RBI/1999-00/9999");
      await expect(page.locator(".still")).toBeVisible();
      expect(await barriers(page)).toEqual([]);
      await page.goto("about:blank");
      await open(page, "doubt", "#date=2027-01-01&rule=rbi:md:12961");
      expect(await barriers(page)).toEqual([]);
    });
  }
}

test.describe("when it refuses", () => {
  test.use({ mayFail: true });
  test("no barrier either", async ({ page }) => {
    await page.route("**/bundle/graph.*", (r) => r.fulfill({ status: 404, body: "" }));
    await page.goto(address("small"));
    await expect(page.getByRole("alert")).toBeVisible();
    expect(await barriers(page)).toEqual([]);
  });
});
