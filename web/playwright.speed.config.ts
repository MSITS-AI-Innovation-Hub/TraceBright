// Time to content on the live data, kept out of the default run. It builds the page against the live API, serves it
// with `vite preview`, and walks the main clicks (e2e/speed.live.ts). The API's address comes from
// infra/.build/deployed.json and the access key from infra/.build/access-key.txt, both read here at run time and
// never printed. It starts no draft and changes nothing.
//   npx playwright test -c playwright.speed.config.ts
// TB_SPEED_HOVER=0 clicks with no rest on the link first (default 100 ms).
import { readFileSync } from "node:fs";
import { defineConfig, devices } from "@playwright/test";

const build = new URL("../infra/.build/", import.meta.url);
const api = (JSON.parse(readFileSync(new URL("deployed.json", build), "utf8")).function_url as string).replace(/\/$/, "");
process.env.TB_SPEED_KEY = readFileSync(new URL("access-key.txt", build), "utf8").trim();

const PORT = 5184;
const OUT = "node_modules/.speed-dist";

export default defineConfig({
  testDir: "e2e",
  testMatch: /speed\.live\.ts/,
  timeout: 15 * 60_000,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${PORT}`, ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } },
  webServer: {
    command: `npx vite build --outDir ${OUT} --emptyOutDir && npx vite preview --outDir ${OUT} --port ${PORT} --strictPort`,
    env: { VITE_API_URL: api },
    url: `http://localhost:${PORT}`,
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
