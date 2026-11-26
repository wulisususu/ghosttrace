/**
 * Console acceptance in a real browser (spec playwright-console-acceptance; PRD FR-10 layout, NFR-09).
 * Runs against scripts/e2e_server.py (real API + built console, simulated runner, seeded data).
 */
import { defineConfig } from "@playwright/test";

export const VIEWPORTS = {
  "desktop-1280": { width: 1280, height: 800 },
  "desktop-1440": { width: 1440, height: 900 },
  "desktop-1920": { width: 1920, height: 1080 },
  "mobile-390": { width: 390, height: 844 },
} as const;

export default defineConfig({
  testDir: "./e2e",
  testIgnore: ["**/live.spec.ts"],
  timeout: 45_000,
  expect: { timeout: 10_000 },
  fullyParallel: true,
  workers: process.env.CI ? 2 : undefined,
  retries: process.env.CI ? 1 : 0,
  reporter: [
    ["list"],
    ["html", { open: "never", outputFolder: "playwright-report" }],
    ["json", { outputFile: "test-results/results.json" }],
  ],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:8090",
    trace: "retain-on-failure",
    locale: "en-US",
    timezoneId: "UTC",
  },
  // Reduced matrix (spec design): every page in en + light on all four viewports; language/theme, network and evidence
  // cases (@pair) at 1440 and 390; role cases (@single) at 1440. Tags keep the reduced cases out instead of skipping.
  projects: Object.entries(VIEWPORTS).map(([name, viewport]) => ({
    name,
    grepInvert: name === "desktop-1440" ? undefined : name === "mobile-390" ? /@single/ : /@pair|@single/,
    use: { browserName: "chromium" as const, viewport, ...(name.startsWith("mobile") ? { isMobile: true, hasTouch: true } : {}) },
  })),
});
