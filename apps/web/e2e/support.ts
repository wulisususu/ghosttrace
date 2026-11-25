import { expect, type Locator, type Page, type TestInfo } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export type Role = "viewer" | "operator" | "approver" | "admin";
export type Lang = "en" | "zh";
export type Theme = "light" | "dark";

export const HERE = path.dirname(fileURLToPath(import.meta.url));
const TOKENS = process.env.E2E_TOKENS_FILE ?? path.resolve(HERE, "../../../var/e2e/tokens.json");

/** Tokens come from the e2e server's 0600 file; they are never printed or attached to the report. */
function token(role: Role): string {
  return (JSON.parse(fs.readFileSync(TOKENS, "utf8")) as Record<string, string>)[role];
}

/** Sign in through the real session endpoint: the browser context then carries the HttpOnly session cookie. */
export async function login(page: Page, role: Role): Promise<void> {
  const r = await page.request.post("/api/v1/session", { data: { token: token(role) } });
  expect(r.status(), "sign-in").toBe(200);
}

export async function prefs(page: Page, lang: Lang = "en", theme: Theme = "light"): Promise<void> {
  await page.addInitScript(([l, t]) => {
    localStorage.setItem("gt-lang", l);
    localStorage.setItem("gt-theme", t);
  }, [lang, theme] as const);
  await page.emulateMedia({ colorScheme: theme });
}

export async function csrf(page: Page): Promise<string> {
  return (await page.context().cookies()).find((c) => c.name === "ghosttrace_csrf")?.value ?? "";
}

/** IDs from the seeded data (dev_preview seed: GT-F001 diagnosed + simulated repair, GT-F004 blocked). */
export async function seeded(page: Page): Promise<{ incident: string; security: string; patch: string; verification: string }> {
  const incidents = (await (await page.request.get("/api/v1/incidents?state=")).json()).items as { id: string; category: string }[];
  const patches = (await (await page.request.get("/api/v1/patches")).json()) as { id: string }[];
  const verifications = (await (await page.request.get("/api/v1/verifications")).json()) as { id: string }[];
  return {
    incident: incidents.find((i) => i.category === "application.code_exception")!.id,
    security: incidents.find((i) => i.category === "security.blocked_tool")!.id,
    patch: patches[0].id,
    verification: verifications[0].id,
  };
}

/** The page never scrolls sideways (wide tables scroll inside their own container). */
export async function noHorizontalScroll(page: Page): Promise<void> {
  const [scroll, inner] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(scroll, `page width ${scroll} > viewport ${inner}`).toBeLessThanOrEqual(inner);
}

/**
 * The control is inside the viewport when scrolled to the middle, and nothing (e.g. the phone's fixed bottom nav)
 * sits on top of it: the topmost element at its centre is the control itself or one of its children.
 */
export async function unobscured(control: Locator): Promise<void> {
  await expect(control).toBeVisible();
  await control.evaluate((el) => el.scrollIntoView({ block: "center", inline: "center" }));
  const result = await control.evaluate((el) => {
    const r = el.getBoundingClientRect();
    const x = r.left + r.width / 2;
    const y = r.top + r.height / 2;
    const inside = r.top >= 0 && r.left >= 0 && r.bottom <= window.innerHeight && r.right <= window.innerWidth;
    const hit = document.elementFromPoint(x, y);
    return { inside, covered: !hit || !(hit === el || el.contains(hit)), by: hit ? hit.outerHTML.slice(0, 120) : null };
  });
  expect(result.inside, "control inside the viewport").toBe(true);
  expect(result.covered, `control covered by ${result.by}`).toBe(false);
}

/** Raw dictionary keys on screen mean a missing translation (keys are camelCase; API values use snake_case). */
export async function noRawKeys(page: Page): Promise<void> {
  const text = await page.locator("body").innerText();
  const leaked = text.match(/\b(?:nav|common|overview|incidents|patches|verification|security|runners|settings|guide|login|lab|recovery|reconcile|securityReview)\.[a-z][A-Za-z]*\b(?![_.])/g);
  expect(leaked ?? [], "untranslated keys").toEqual([]);
}

/** WCAG contrast of the main heading and body text against the page background. */
export async function contrastOk(page: Page): Promise<void> {
  const ratios = await page.evaluate(() => {
    const rgb = (s: string) => (s.match(/\d+(\.\d+)?/g) ?? ["0", "0", "0"]).slice(0, 3).map(Number);
    const lum = ([r, g, b]: number[]) => {
      const c = [r, g, b].map((v) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; });
      return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    };
    const ratio = (a: number[], b: number[]) => { const [l1, l2] = [lum(a), lum(b)].sort((x, y) => y - x); return (l1 + 0.05) / (l2 + 0.05); };
    const bg = rgb(getComputedStyle(document.body).backgroundColor);
    return [...document.querySelectorAll("h1, main p, nav a")].slice(0, 12)
      .filter((el) => (el as HTMLElement).offsetParent !== null && !el.closest(".scope-invert, [class*='bg-accent'], [class*='bg-fg']"))
      .map((el) => ({ tag: el.tagName, text: (el.textContent ?? "").slice(0, 30), ratio: ratio(rgb(getComputedStyle(el).color), bg) }));
  });
  for (const r of ratios) expect(r.ratio, `${r.tag} "${r.text}" contrast`).toBeGreaterThanOrEqual(4.5);
}

export async function shot(page: Page, info: TestInfo, name: string): Promise<void> {
  await info.attach(name, { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
}
