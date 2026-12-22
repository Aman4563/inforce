import { defineConfig } from "@playwright/test";

// Chrome flags for the spike, recorded in the results JSON. Headed Chrome on macOS has WebGPU
// on by default; these only stop Chrome from throttling a window that is not in front.
export const SPIKE_CHROME_ARGS = [
  "--disable-background-timer-throttling",
  "--disable-renderer-backgrounding",
  "--disable-backgrounding-occluded-windows",
];

export default defineConfig({
  testDir: ".",
  timeout: 6 * 60 * 60 * 1000,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: "http://localhost:4173" },
  projects: [
    {
      name: "spike-chrome",
      testMatch: /spike\/(run|answer)\.spec\.ts$/,
      use: {
        channel: "chrome",
        headless: false,
        viewport: { width: 1000, height: 700 },
        launchOptions: { args: SPIKE_CHROME_ARGS },
      },
    },
  ],
  webServer: {
    command: "npx vite build && npx vite preview --port 4173 --strictPort",
    url: "http://localhost:4173/spike/index.html",
    reuseExistingServer: false,
    timeout: 300_000,
  },
});
