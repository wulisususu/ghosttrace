/**
 * The public console as a judge sees it: sign in with the viewer token, then GET only. Any other request fails the
 * test before it leaves the browser. Run with playwright.live.config.ts only.
 */
import { expect, test } from "@playwright/test";
import { noHorizontalScroll, shot } from "./support";

const WRITE = /Run diagnosis|Reproduce in lab|Cancel incident|Verify in sandbox|Reject|Approve for lab|Apply to lab|Inject|Restore now|Revoke|Apply this plan|Record security review/;

let refused: string[] = [];

test.beforeEach(async ({ page }) => {
  const token = process.env.GT_LIVE_VIEWER_TOKEN;
  test.skip(!token, "GT_LIVE_VIEWER_TOKEN is not set");
  refused = [];
  // Read-only by construction: anything but GET (and the sign-in itself) is aborted in the browser and fails the test.
  await page.route("**/*", (route) => {
    const req = route.request();
    if (req.method() === "GET" || req.method() === "HEAD") return route.fallback();
    refused.push(`${req.method()} ${new URL(req.url()).pathname}`);
    return route.abort("blockedbyclient");
  });
  const r = await page.request.post("/api/v1/session", { data: { token } });
  expect(r.status()).toBe(200);
});

test.afterEach(() => {
  expect(refused, "requests other than GET").toEqual([]);
});

test("the judge is a viewer and sees no write action anywhere", async ({ page }, info) => {
  const me = await (await page.request.get("/api/v1/session/me")).json();
  expect(me.roles).toEqual(["viewer"]);
  const incidents = (await (await page.request.get("/api/v1/incidents?state=&limit=5")).json()).items as { id: string }[];
  const patches = (await (await page.request.get("/api/v1/patches")).json()) as { id: string; status: string }[];
  const applied = patches.find((p) => p.status === "applied_to_lab");
  const paths = ["/", "/guide", "/incidents", ...(incidents[0] ? [`/incidents/${incidents[0].id}`] : []), "/patches",
    ...(applied ? [`/patches/${applied.id}`] : []), "/verifications", "/runners", "/security", "/settings"];
  for (const path of paths) {
    await page.goto(path);
    await expect(page.locator("main h1").first(), path).toBeVisible();
    await noHorizontalScroll(page);
    await expect(page.getByRole("button", { name: WRITE }), `write action on ${path}`).toHaveCount(0);
    await shot(page, info, `live${path.replace(/\//g, "_") || "_root"}`);
  }
});

test("the main line: overview → guided demo → an applied patch with real, verified evidence", async ({ page }, info) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Guided demo" }).first().click();
  await expect(page.locator("main h1").first()).toContainText("Guided demo");
  const patches = (await (await page.request.get("/api/v1/patches")).json()) as { id: string; status: string }[];
  const applied = patches.find((p) => p.status === "applied_to_lab");
  test.skip(!applied, "no applied patch on the public site");
  await page.goto(`/patches/${applied!.id}`);
  await expect(page.getByText("applied to lab").first()).toBeVisible();
  await expect(page.getByText("real run").first()).toBeVisible();
  await expect(page.getByText("verified", { exact: true }).first()).toBeVisible();
  await shot(page, info, "live-main-line");
});
