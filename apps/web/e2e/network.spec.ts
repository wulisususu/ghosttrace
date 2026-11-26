/** Network failures are shown as what they are: readable, with a retry, never a raw parser error. */
import { expect, test } from "@playwright/test";
import { login, prefs } from "./support";

test.beforeEach(async ({ page }) => {
  await prefs(page);
  await login(page, "viewer");
});

test("connection lost: error with retry, then the page recovers", { tag: "@pair" }, async ({ page }) => {
  let broken = true;
  await page.route((url) => url.pathname === "/api/v1/incidents",
    (route) => (broken ? route.abort("connectionrefused") : route.fallback()));
  await page.goto("/incidents?state=");
  const alert = page.getByRole("alert");
  await expect(alert).toBeVisible({ timeout: 20_000 });
  await expect(alert).not.toContainText(/SyntaxError|Unexpected token/);
  broken = false;
  await alert.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.locator("main h1").first()).toContainText("Incidents");
});

test("500 with the GhostTrace error body: code and request id", { tag: "@pair" }, async ({ page }) => {
  await page.route("**/api/v1/security/events*", (route) => route.fulfill({
    status: 500, contentType: "application/json",
    body: JSON.stringify({ error: { code: "internal_error", message: "internal server error" }, request_id: "req_e2e_500" }) }));
  await page.goto("/security");
  const alert = page.getByRole("alert").first();
  await expect(alert).toContainText("internal_error", { timeout: 20_000 });
  await expect(alert).toContainText("req_e2e_500");
});

test("502 HTML page from a proxy: readable, no SyntaxError", { tag: "@pair" }, async ({ page }) => {
  await page.route("**/api/v1/overview", (route) => route.fulfill({
    status: 502, contentType: "text/html", body: "<html><body><h1>502 Bad Gateway</h1></body></html>" }));
  await page.goto("/");
  const alert = page.getByRole("alert").first();
  await expect(alert).toContainText("HTTP 502", { timeout: 20_000 });
  await expect(alert).not.toContainText(/SyntaxError|Unexpected token|JSON/);
});

test("403 on a page: the permission message", { tag: "@pair" }, async ({ page }) => {
  await page.route("**/api/v1/runners", (route) => route.fulfill({
    status: 403, contentType: "application/json",
    body: JSON.stringify({ error: { code: "forbidden", message: "role 'operator' required" }, request_id: "req_e2e_403" }) }));
  await page.goto("/runners");
  await expect(page.getByRole("alert").first()).toContainText("forbidden", { timeout: 20_000 });
});

test("401 on the session: back to the login page", { tag: "@pair" }, async ({ page }) => {
  await page.route("**/api/v1/session/me", (route) => route.fulfill({
    status: 401, contentType: "application/json", body: JSON.stringify({ error: { code: "unauthorized", message: "expired" } }) }));
  await page.goto("/patches");
  await expect(page.getByTestId("login")).toBeVisible();
});
