// The page in real browsers, built with the small data files of scripts/web_test_data.py. On GitHub
// in Chromium, Firefox and WebKit; elsewhere in Chromium alone. `npm run test:real` takes the
// app's own data files, on the machine that holds them.
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";
import { SITES, type Site, address } from "./tests/page/sites.ts";

const WEB = path.dirname(fileURLToPath(import.meta.url));
const EVERY = Boolean(process.env.CI);
const REAL = Boolean(process.env.INFORCE_REAL);

function server(name: Site) {
  const made = path.join(WEB, ".data", name);
  if (!existsSync(path.join(made, "python.json"))) {
    throw new Error("run `uv run python scripts/web_test_data.py` first");
  }
  // two sites at a time, each in its own folder, so Vite's lock on the project is not needed
  const at = "--config page.vite.config.ts --bypass-lock";
  return {
    command: `npx vite build ${at} && npx vite preview ${at} --host 127.0.0.1 --port ${SITES[name]} --strictPort`,
    cwd: WEB,
    env: {
      INFORCE_BUNDLE: name === "corpus" ? path.join(WEB, "public", "bundle") : path.join(made, "bundle"),
      INFORCE_BUNDLE_HASH: JSON.parse(readFileSync(path.join(made, "python.json"), "utf8")).index_hash as string,
      INFORCE_DIST: `dist-test/${name}`,
    },
    url: address(name),
    reuseExistingServer: false,
    timeout: 60_000,
  };
}

const small = { testIgnore: [/real\.spec/, /touch\.spec/] };
const touch = { testMatch: /touch\.spec/ };

export default defineConfig({
  testDir: "tests/page",
  outputDir: "dist-test/results",
  timeout: 30_000,
  expect: { timeout: 5_000 },
  fullyParallel: true,
  forbidOnly: EVERY,
  workers: EVERY ? 4 : 2,
  reporter: [["list"]],
  use: { viewport: { width: 1280, height: 860 }, locale: "en-IN", contextOptions: { reducedMotion: "reduce" } },
  projects: REAL
    ? [{ name: "real", testMatch: /real\.spec/, use: { browserName: "chromium" } }]
    : [
        { name: "chromium", ...small, use: { browserName: "chromium" } },
        { name: "phone", ...touch, use: devices["Pixel 7"] },
        ...(EVERY
          ? [
              { name: "firefox", ...small, use: { browserName: "firefox" as const } },
              { name: "webkit", ...small, use: { browserName: "webkit" as const } },
              { name: "iphone", ...touch, use: devices["iPhone 15"] },
            ]
          : []),
      ],
  webServer: REAL ? [server("corpus")] : [server("small"), server("doubt")],
});
