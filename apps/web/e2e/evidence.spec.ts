/**
 * Real vs simulated evidence. Simulated: the seeded data (FakeLabExecutor, always SIMULATED). Real: recorded API
 * responses of GT-F001 ai-smoke-1 from the lab host (fixtures/recorded/ai-smoke-1/README.md), routed into the page;
 * no row with execution_mode = real is ever written to the test database.
 */
import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { HERE, login, noHorizontalScroll, prefs, seeded, shot } from "./support";

const RECORDED = path.resolve(HERE, "fixtures/recorded/ai-smoke-1");
const PATCH = "5435d55c-a8b2-40ee-ba28-495827ea05ee";
const VERIFICATION = "bdd1a153-9ad8-4871-a799-fe4cc7f16081";

async function recorded(page: Page): Promise<void> {
  for (const file of fs.readdirSync(RECORDED).filter((f) => f.endsWith(".json"))) {
    const apiPath = "/api/v1/" + file.replace(/\.json$/, "").split("__").join("/");
    const body = fs.readFileSync(path.join(RECORDED, file), "utf8");
    await page.route((url) => url.pathname === apiPath, (route) => route.fulfill({ status: 200, contentType: "application/json", body }));
  }
}

test.beforeEach(async ({ page }) => {
  await prefs(page);
  await login(page, "viewer");
});

test("simulated verification: dashed SIMULATED, the note, and never verified", { tag: "@pair" }, async ({ page }, info) => {
  const ids = await seeded(page);
  await page.goto(`/verifications/${ids.verification}`);
  await expect(page.getByText("SIMULATED").first()).toBeVisible();
  await expect(page.getByText(/Ran on the simulated runner/)).toBeVisible();
  await expect(page.getByText("not verified", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("verified", { exact: true })).toHaveCount(0);
  await noHorizontalScroll(page);
  await shot(page, info, "verification-simulated");
});

test("recorded real verification (ai-smoke-1): real run and verified", { tag: "@pair" }, async ({ page }, info) => {
  await recorded(page);
  await page.goto(`/verifications/${VERIFICATION}`);
  await expect(page.getByText("real run").first()).toBeVisible();
  await expect(page.getByText("verified", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("SIMULATED")).toHaveCount(0);
  await shot(page, info, "verification-recorded-real");
});

test("recorded real patch (ai-smoke-1): applied to lab, the approval and its digest", { tag: "@pair" }, async ({ page }, info) => {
  await recorded(page);
  await page.goto(`/patches/${PATCH}`);
  await expect(page.locator("main h1").first()).toBeVisible();
  await expect(page.getByText("applied to lab").first()).toBeVisible();
  await expect(page.getByText("sha256:749bb4c2f15f93ad0e77f93d984a4bf5662239f51b69d26ac4580236e5cbed91").first()).toBeVisible();
  await expect(page.getByText("real run").first()).toBeVisible();
  await noHorizontalScroll(page);
  await shot(page, info, "patch-recorded-real");
});
