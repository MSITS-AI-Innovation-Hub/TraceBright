// The deployed page on AWS. CLOUD_URL is the page address and CLOUD_KEY the access key
// (infra/.build/access-key.txt). Screenshots go to screenshots/cloud/ (git-ignored: drafts can hold MDRS text).
//   CLOUD_URL=https://main.<id>.amplifyapp.com CLOUD_KEY=... npx playwright test -c playwright.cloud.config.ts
// CLOUD_RUN_ID=<id> reviews a run that already exists instead of starting one; CLOUD_SHOTS=<folder> moves the screenshots.
import { defineConfig, devices } from "@playwright/test";

declare const process: { env: Record<string, string | undefined> };

export default defineConfig({
  testDir: "e2e",
  testMatch: /cloud\.spec\.ts/,
  timeout: 30 * 60_000,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: process.env.CLOUD_URL, ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } },
});
