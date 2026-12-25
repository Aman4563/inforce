// With other data files than its own the page shows no rule at all, and says so in plain words.
import type { Page, Route } from "@playwright/test";
import { address } from "./sites.ts";
import { expect, test } from "./shared.ts";

test.use({ mayFail: true });

async function refused(page: Page, words: string): Promise<void> {
  const box = page.getByRole("alert");
  await expect(box).toContainText(words);
  await expect(box.getByRole("button", { name: "Load again" })).toBeVisible();
  for (const shown of [".tile", ".plot", "#rule-name", "#app"]) await expect(page.locator(shown)).toHaveCount(0);
  await expect(page.getByText(/\bin force\b(?! ?\?)|\bwithdrawn\b/i)).toHaveCount(0);
}

const change = (how: (text: string) => string) => async (route: Route) => {
  const answer = await route.fetch();
  await route.fulfill({ response: answer, body: how(await answer.text()) });
};

test("files that cannot be had", async ({ page }) => {
  await page.route("**/bundle/graph.*", (r) => r.fulfill({ status: 404, body: "" }));
  await page.goto(address("small"));
  await refused(page, "The rules could not be loaded.");
});

test("no connection", async ({ page }) => {
  await page.route("**/bundle/**", (r) => r.abort());
  await page.goto(address("small"));
  await refused(page, "Check your connection");
});

test("a file that is not the one the manifest lists", async ({ page }) => {
  // one status, turned from ended to in force
  await page.route("**/bundle/graph.*", change((t) => t.replace('"WITHDRAWN_BY"', '"REFERS_TO"   ')));
  await page.goto(address("small"));
  await refused(page, "The rules did not arrive whole.");
});

test("files that fit each other, and are another site's", async ({ page }) => {
  await page.route("**/bundle/**", async (r) => {
    const url = r.request().url().replace(address("small"), address("doubt"));
    await r.fulfill({ response: await r.fetch({ url }) });
  });
  await page.goto(address("small"));
  await refused(page, "are not the ones it was made for");
});

test("a fault in the page itself", async ({ page }) => {
  await page.addInitScript(() => { Object.defineProperty(window, "ResizeObserver", { value: undefined }); });
  await page.goto(address("small"));
  await refused(page, "Something in this page is broken.");
});
