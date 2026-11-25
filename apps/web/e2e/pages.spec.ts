/**
 * Core pages at 1280×800, 1440×900, 1920×1080 and 390×844 (PRD FR-10 / NFR-09): no sideways page scroll, the core
 * action visible and not covered (e.g. by the phone's bottom navigation), long diffs scroll in their own box.
 * Language and theme: en + light on every viewport; zh + dark and en + dark at 1440 and 390.
 */
import { expect, test, type Page } from "@playwright/test";
import { contrastOk, login, noHorizontalScroll, noRawKeys, prefs, seeded, shot, unobscured, type Lang, type Theme } from "./support";

type PageCase = { name: string; path: (ids: Awaited<ReturnType<typeof seeded>>) => string; ready: (page: Page) => Promise<void>; action?: (page: Page) => ReturnType<Page["getByRole"]> };

const h1 = (page: Page) => expect(page.locator("main h1").first()).toBeVisible();

const PAGES: PageCase[] = [
  { name: "dashboard", path: () => "/", ready: h1, action: (p) => p.getByRole("link", { name: /^(Guided demo|引导演示) →$/ }) },
  { name: "guide", path: (ids) => `/guide/${ids.incident}`, ready: h1 },
  { name: "incidents", path: () => "/incidents?state=", ready: h1, action: (p) => p.getByRole("searchbox") },
  { name: "incident", path: (ids) => `/incidents/${ids.incident}`, ready: h1, action: (p) => p.getByRole("button", { name: /Run diagnosis|运行诊断/ }) },
  { name: "patch", path: (ids) => `/patches/${ids.patch}`, ready: h1, action: (p) => p.getByRole("button", { name: /Approve for lab|批准/ }).first() },
  { name: "verification", path: (ids) => `/verifications/${ids.verification}`, ready: h1 },
  { name: "verifications", path: () => "/verifications", ready: h1 },
  { name: "runners", path: () => "/runners", ready: h1 },
  { name: "security", path: () => "/security", ready: h1, action: (p) => p.getByRole("link", { name: /Export OCSF|导出 OCSF/ }).first() },
];

const COMBOS: { lang: Lang; theme: Theme; tag?: string }[] = [
  { lang: "en", theme: "light" },
  { lang: "zh", theme: "dark", tag: "@pair" },
  { lang: "en", theme: "dark", tag: "@pair" },
];

for (const combo of COMBOS) {
  for (const pc of PAGES) {
    test(`${pc.name} · ${combo.lang} · ${combo.theme}`, { tag: combo.tag ? [combo.tag] : [] }, async ({ page }, info) => {
      await prefs(page, combo.lang, combo.theme);
      await login(page, "admin");
      const ids = await seeded(page);
      await page.goto(pc.path(ids));
      await pc.ready(page);
      await expect(page.locator("html")).toHaveAttribute("lang", combo.lang === "zh" ? "zh-CN" : "en");
      await expect(page.locator("html")).toHaveAttribute("data-theme", combo.theme);
      await noHorizontalScroll(page);
      await noRawKeys(page);
      await contrastOk(page);
      if (pc.action) await unobscured(pc.action(page));
      if (info.project.name === "mobile-390") {
        await unobscured(page.getByRole("button", { name: /More|更多/ }));
      }
      await shot(page, info, `${pc.name}-${combo.lang}-${combo.theme}`);
    });
  }
}

test("a long diff scrolls inside its own box, not the page", async ({ page }, info) => {
  await prefs(page);
  await login(page, "admin");
  const ids = await seeded(page);
  await page.goto(`/patches/${ids.patch}`);
  await h1(page);
  await page.getByRole("button", { name: /raw/i }).click();
  const raw = page.getByTestId("raw-diff");
  await expect(raw).toBeVisible();
  // Make it long and wide, as a real multi-file patch would be.
  await raw.evaluate((el) => { el.textContent = Array.from({ length: 400 }, (_, i) => `+ line ${i} ${"x".repeat(240)}`).join("\n"); });
  const box = await raw.evaluate((el) => ({ sh: el.scrollHeight, ch: el.clientHeight, sw: el.scrollWidth, cw: el.clientWidth,
    overflow: getComputedStyle(el).overflow }));
  expect(box.sh).toBeGreaterThan(box.ch);
  expect(box.sw).toBeGreaterThan(box.cw);
  expect(box.overflow).toBe("auto");
  await raw.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await noHorizontalScroll(page);
  await shot(page, info, "long-diff");
});

test("login page: language switch and the stored theme", async ({ page }, info) => {
  await prefs(page, "en", "dark");
  await page.goto("/");
  await expect(page.getByTestId("login")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "中文" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("GhostTrace");
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await noHorizontalScroll(page);
  await unobscured(page.getByRole("button", { name: /登录|Sign in/ }));
  await shot(page, info, "login");
});
