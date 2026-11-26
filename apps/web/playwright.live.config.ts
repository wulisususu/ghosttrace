/**
 * Read-only acceptance of the public console as a judge sees it (spec playwright-console-acceptance, requirement 8).
 * The token comes only from GT_LIVE_VIEWER_TOKEN; it is never written to the repository, logs, screenshots or the report.
 * Run by the owner (or with the owner's authorisation): `GT_LIVE_VIEWER_TOKEN=… pnpm e2e:live`.
 */
import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  testMatch: ["**/live.spec.ts"],
  timeout: 60_000,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report-live" }]],
  use: {
    baseURL: process.env.GT_LIVE_URL ?? "https://gt.wulisu.top",
    trace: "off", // a trace would record the sign-in request body (the token)
    locale: "en-US",
    timezoneId: "UTC",
  },
  projects: [
    { name: "live-1440", use: { browserName: "chromium", viewport: { width: 1440, height: 900 } } },
    { name: "live-390", use: { browserName: "chromium", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
  ],
});
