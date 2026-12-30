// What the page says of itself, and that it keeps to itself.
import { readFileSync } from "node:fs";
import { address } from "./sites.ts";
import { day, expect, open, slider, test } from "./shared.ts";

test("the title, the heading and what stands below it", async ({ page }) => {
  await open(page, "small");
  await expect(page).toHaveTitle("inforce: which RBI rules are in force");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Which RBI rules are in force?");
  await expect(page.locator(".lead")).toHaveText(
    /^\s*See which Reserve Bank of India rules for NBFCs and payment firms applied on any date, what ended\s+them, and what changes next\.\s*$/,
  );
  await expect(page.locator(".fine")).toHaveText(
    /^\s*NBFCs are finance companies that are not banks\. RBI's own pages are the source\.\s+Not endorsed by RBI, not legal advice\.\s*$/);
  await expect(page.locator("#credit")).toHaveText("Based on information from the Reserve Bank of India. Not endorsed by RBI.");
});

test("it is served with the headers that the site has", async ({ request }) => {
  const rules = JSON.parse(readFileSync(new URL("../../vercel.json", import.meta.url), "utf8")).headers;
  const answer = await request.get(address("small"));
  for (const { key, value } of rules[0].headers) expect(answer.headers()[key.toLowerCase()]).toBe(value);
  const policy: string = rules[0].headers.find((h: { key: string }) => h.key === "Content-Security-Policy").value;
  expect(policy).toContain("default-src 'none'");
  // no source but the site itself, and nothing written into the page is run
  expect(policy.match(/'[^']+'|https?:\S*|\*|data:|blob:/g)!.filter((s) => !["'none'", "'self'", "'script'"].includes(s))).toEqual([]);
});

test.describe("a request to anywhere else", () => {
  test.use({ mayFail: true });
  test("fails, whichever way it is made", async ({ page }) => {
    let asked = 0;
    await page.route("https://example.org/**", (r) => { asked++; return r.fulfill({ body: "x" }); });
    await open(page, "small");
    const stopped = await page.evaluate(async () => {
      const out: string[] = [];
      document.addEventListener("securitypolicyviolation", (e) => out.push(e.effectiveDirective));
      const fetched = await fetch("https://example.org/a").then(() => "fetched", () => "stopped");
      navigator.sendBeacon?.("https://example.org/b", "x");
      const img = document.createElement("img");
      img.src = "https://example.org/c.png";
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = "https://example.org/d.css";
      document.head.append(link);
      await new Promise((r) => { img.onerror = r; document.body.append(img); });
      await new Promise((r) => setTimeout(r, 200));
      return { fetched, out };
    });
    expect(stopped.fetched).toBe("stopped");
    expect(stopped.out).toEqual(expect.arrayContaining(["connect-src", "img-src"]));
    expect(asked).toBe(0);
  });
});

test("it leaves nothing behind but that the first look has moved", async ({ page, context }) => {
  await open(page, "small");
  await slider(page).press("ArrowLeft");
  expect(await context.cookies()).toEqual([]);
  expect(await page.evaluate(() => [localStorage.length, Object.keys(sessionStorage).filter((k) => k !== "inforce.moved").length])).toEqual([0, 0]);
});

test("RBI's pages are named, and none is linked to", async ({ page }) => {
  await open(page, "small", "#rule=rbi:md:12957");
  await expect(page.locator(".address code")).toHaveText("www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12957");
  const links = await page.locator("[href], [src], [action], [data-href]").evaluateAll((all) =>
    all.map((a) => a.getAttribute("href") ?? a.getAttribute("src") ?? "").filter((x) => !x.startsWith("#")));
  expect(links.filter((x) => /rbi\.org/i.test(x))).toEqual([]);
  expect([...new Set(links.filter((x) => /^https?:/.test(x)))]).toEqual(["https://github.com/Aman4563/inforce"]);
});

test("the address can be copied", async ({ page, context, browserName }) => {
  if (browserName === "chromium") await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await open(page, "small", "#rule=rbi:md:12957");
  await page.getByRole("button", { name: "Copy address" }).click();
  if (browserName === "chromium") {
    await expect(page.locator(".address .said")).toHaveText("Copied");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12957");
  } else {
    await expect(page.locator(".address .said")).toHaveText(/^(Copied|Selected: copy it with your keyboard)$/);
  }
});

test("without a net it works on, once it is loaded", async ({ page, context }) => {
  await open(page, "small");
  await context.setOffline(true);
  await slider(page).press("Home");
  await expect(day(page)).not.toHaveText("25 December 2026");
  await page.getByRole("button", { name: /^Today/ }).click();
  await page.getByRole("searchbox").fill("credit facilities");
  await page.locator(".found button").first().click();
  await expect(page.locator("#rule-name")).toHaveText("Credit Facilities Directions, 2025");
  await page.getByText("These rules as a list, with their names").click();
  await expect(page.locator(".board tbody tr")).toHaveCount(8);
});

test("what is not in here is said at the chart, near the end, and where nothing is found", async ({ page }) => {
  await open(page, "small");
  const lack = "Circulars in force that are not Master Directions are not in here";
  await expect(page.locator(".chart .counted").filter({ hasText: lack })).toHaveCount(1);
  await expect(page.locator("#about section", { has: page.getByRole("heading", { name: "Not in here" }) })).toContainText(lack);
  await page.getByRole("searchbox").fill("zebra crossing");
  await expect(page.locator("#query-said")).toContainText(`held here. The circular may still exist. ${lack}`);
});

test("what the page means by its words stands where they are first used", async ({ page }) => {
  await open(page, "small");
  await expect(page.locator(".chart .counted").first()).toHaveText(
    "“Not yet withdrawn” means begun, and not ended by anything that we found. Such a circular may not have applied any more. " +
      "RBI withdrew 7 of them only on 28 November 2025: its new Directions have taken in what they said, or they had become obsolete.");
  await expect(page.locator(".chart .keys")).toHaveText("Not yet withdrawnNot known");
  await expect(page.locator(".chart .counted").filter({ hasText: "held here, which means that a program read them. " })).toHaveCount(1);
  await expect(page.locator("label[for=query]")).toContainText("known only by their number or date, because other documents name them");
});

test("near the end it says how long it is open when a rule began that is known by its number only", async ({ page }) => {
  await open(page, "small");
  await expect(page.locator("#about section", { hasText: "circulars known by number" })).toContainText(
    "Only a rule's own page says when it begins. Of the 8 pages held here 2 name a first day after their issue, the last of them 129 days " +
      "after it. So a circular known by number has the sign of an open question for the first year after its issue. " +
      "Some firms, or a part of a rule, get more time, here up to 177 days. So its card says for good that it may have begun later.");
});

test("near the end it says from when a rule is open that RBI ended without a day", async ({ page }) => {
  await open(page, "small");
  await expect(page.locator("#about section", { hasText: "Where it is not sure" })).toContainText(
    "Of 5 rules we know that RBI ended them, but not when. They are “Not known” from the first 1 July after their issue on, or after " +
      "the last amendment to them that is linked here.");
});

test("near the end it says who wrote the words by which a rule is found by its subject", async ({ page }) => {
  await open(page, "small");
  await expect(page.locator("#about section", { hasText: "By subject" }).last()).toContainText(
    "RBI's titles name few subjects. So 3 rules held here have search words besides, such as “lending against gold”: only rules that were in " +
      "force on 22 December 2026 or issued since 2025. A language model wrote these words, from the first part of a short rule and from some " +
      "headings and paragraphs of a long one, and nobody has confirmed them yet. They say what a rule is about, not what it says.");
  await page.goto("about:blank");
  await open(page, "doubt");
  await expect(page.locator("#about section", { hasText: "By subject" })).toHaveCount(0);
});

test("near the end it says how much a language model read that nobody has confirmed", async ({ page }) => {
  await open(page, "doubt");
  await expect(page.locator("#about section", { hasText: "Where it is not sure" })).toContainText(
    "What the program could not read, a language model did: when 1 rule ended, as RBI's text names only its subject, and how 7 rules begin, " +
      "for whom or in what part. Nobody has confirmed these readings yet.");
  await page.goto("about:blank");
  await open(page, "small");
  await expect(page.locator("#about section", { hasText: "Where it is not sure" })).toContainText(
    "What the program could not read, a language model did: how 1 rule begins, for whom or in what part. Nobody has confirmed this reading yet.");
});

test("near the end it says how it was checked, and what is still open", async ({ page }) => {
  await open(page, "small");
  const own = page.locator("#checked");
  await expect(own.getByRole("heading", { level: 3 })).toHaveText(["What was hard", "How it was compared", "What is still open"]);
  await expect(own).toContainText("40 pairs of a rule and a date were drawn by lot on 25 December 2026, half of them where a status had just been " +
    "corrected. A language model compared what the page said of each with RBI's own pages, sentence by sentence.");
  await expect(own).toContainText("For 32 nothing was false. What was false for the other 8 has been corrected since.");
  await expect(own).toContainText("Then 20 more were drawn, only of rules that the page has in force without an open question on a day before " +
    "28 November 2025. Nothing on RBI's pages speaks against any of the 20. For 2 of them the page gave the day of issue as the first day, though " +
    "RBI's text names another beginning, and their cards say so now.");
  await expect(own).toContainText("A language model compared 60 pairs of a rule and a date with RBI's own pages. Something was wrong for 10 of them, " +
    "and has been corrected since. No person has repeated this yet, and no lawyer has checked any of it.");
  await expect(own).toContainText("We don't know which of the rules with the sign of an open question still applied.");
});
