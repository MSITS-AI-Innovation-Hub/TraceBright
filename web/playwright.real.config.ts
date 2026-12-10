// A real run end to end: the page against `python -m api.local` on port 8787, which calls Bedrock.
// Start the API first (see api/local.py) and stop any other Vite dev server for this project (Vite allows one),
// then: npx playwright test -c playwright.real.config.ts   (REAL_RUN_ID=<id> reviews a run that already exists)
import { defineConfig, devices } from "@playwright/test";

declare const process: { env: Record<string, string | undefined> };

const PORT = 5182;

export default defineConfig({
  testDir: "e2e",
  testMatch: /real-run\.spec\.ts/,
  timeout: 25 * 60_000,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${PORT}`, ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } },
  webServer: {
    command: `npx vite --port ${PORT} --strictPort`,
    env: { VITE_API_URL: process.env.VITE_API_URL ?? "http://localhost:8787" },
    url: `http://localhost:${PORT}`,
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
