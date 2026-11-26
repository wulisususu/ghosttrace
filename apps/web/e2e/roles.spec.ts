/** Role-based access in the browser: buttons are hidden without the role, and the server refuses anyway. */
import { expect, test } from "@playwright/test";
import { csrf, login, prefs, seeded, type Role } from "./support";

// Every test here is tagged @single: the configuration runs them at 1440 only.
test.describe.configure({ mode: "parallel" });

const WRITE = /Run diagnosis|Reproduce in lab|Cancel incident|Verify in sandbox|Reject|Approve for lab|Apply to lab|Inject|Restore now|Revoke/;

const EXPECT: Record<Role, { incident: string[]; patch: string[]; lab: string[]; runners: string[] }> = {
  viewer: { incident: [], patch: [], lab: [], runners: [] },
  operator: { incident: ["Run diagnosis", "Reproduce in lab"], patch: ["Verify in sandbox", "Reject"], lab: ["Inject"], runners: [] },
  approver: { incident: [], patch: ["Approve for lab"], lab: [], runners: [] },
  admin: { incident: ["Run diagnosis"], patch: ["Verify in sandbox", "Approve for lab"], lab: ["Inject"], runners: ["Revoke"] },
};

for (const role of Object.keys(EXPECT) as Role[]) {
  test(`${role}: sees exactly the actions of its role`, { tag: "@single" }, async ({ page }) => {
    await prefs(page);
    await login(page, role);
    const me = await (await page.request.get("/api/v1/session/me")).json();
    expect(me.actor_id).toBe(role);
    const ids = await seeded(page);
    const want = EXPECT[role];
    for (const [path, names] of [[`/incidents/${ids.incident}`, want.incident], [`/patches/${ids.patch}`, want.patch],
      ["/lab", want.lab], ["/runners", want.runners]] as const) {
      await page.goto(path);
      await expect(page.locator("main h1").first()).toBeVisible();
      await page.waitForLoadState("networkidle").catch(() => undefined);
      for (const name of names) await expect(page.getByRole("button", { name }).first(), `${role} on ${path}: ${name}`).toBeVisible();
      if (role === "viewer") {
        await expect(page.getByRole("button", { name: WRITE }), `viewer on ${path}`).toHaveCount(0);
      }
    }
    if (role === "approver") await expect(page.getByRole("button", { name: "Verify in sandbox" })).toHaveCount(0);
    if (role === "operator") await expect(page.getByRole("button", { name: "Approve for lab" })).toHaveCount(0);
  });
}

test("viewer: a forced write is refused by the server", { tag: "@single" }, async ({ page }) => {
  await login(page, "viewer");
  const ids = await seeded(page);
  const detail = await (await page.request.get(`/api/v1/incidents/${ids.incident}`)).json();
  const r = await page.request.post(`/api/v1/incidents/${ids.incident}/transitions`, {
    headers: { "X-CSRF-Token": await csrf(page) },
    data: { to_status: "cancelled", reason: "forced from a viewer session", expected_version: detail.row_version },
  });
  expect(r.status()).toBe(403);
  const after = await (await page.request.get(`/api/v1/incidents/${ids.incident}`)).json();
  expect(after.workflow_status).toBe(detail.workflow_status);
});

test("signed out: every route shows the login page, and reads are refused", { tag: "@single" }, async ({ page }) => {
  await prefs(page);
  await login(page, "viewer");
  await page.goto("/incidents");
  await expect(page.locator("main h1").first()).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByTestId("login")).toBeVisible();
  for (const path of ["/", "/patches", "/runners", "/security"]) {
    await page.goto(path);
    await expect(page.getByTestId("login")).toBeVisible();
  }
  expect((await page.request.get("/api/v1/incidents")).status()).toBe(401);
});

test("a wrong token is shown as an error, not a session", { tag: "@single" }, async ({ page }) => {
  await prefs(page);
  await page.goto("/");
  await page.getByLabel("API token").fill("not-a-configured-token-000");
  await page.getByRole("button", { name: /Sign in/ }).click();
  await expect(page.getByRole("alert")).toContainText(/unauthorized|invalid/i);
  await expect(page.getByTestId("login")).toBeVisible();
});
