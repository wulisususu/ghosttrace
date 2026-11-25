import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { en } from "../i18n/en";
import { zh } from "../i18n/zh";
import { format, translate } from "../i18n";
import { ME, mockFetch, renderWithProviders } from "./helpers";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  document.documentElement.lang = "en";
});

function leaves(node: unknown, prefix = ""): Map<string, string> {
  const out = new Map<string, string>();
  for (const [k, v] of Object.entries(node as Record<string, unknown>)) {
    if (typeof v === "string") out.set(prefix + k, v);
    else for (const [kk, vv] of leaves(v, `${prefix}${k}.`)) out.set(kk, vv);
  }
  return out;
}

describe("dictionaries", () => {
  it("Chinese covers every English key, including every status value", () => {
    // integrationNotes is keyed by the backend's English text and only needed in Chinese.
    const enKeys = leaves({ ...en, integrationNotes: {}, scenarios: {} });
    const zhKeys = leaves({ ...zh, integrationNotes: {}, scenarios: {} });
    expect([...enKeys.keys()].filter((k) => !zhKeys.has(k))).toEqual([]);
    expect([...zhKeys.keys()].filter((k) => !enKeys.has(k))).toEqual([]);
    expect([...zhKeys.entries()].filter(([, v]) => !v.trim())).toEqual([]);
  });

  it("translates every fixed integration note the backend sends", () => {
    expect(Object.keys(zh.integrationNotes).length).toBeGreaterThanOrEqual(5);
    expect(Object.keys(zh.rules).sort()).toEqual(Object.keys(en.rules).sort());
    expect(Object.keys(zh.scenarios).sort()).toEqual(["GT-F001", "GT-F002", "GT-F003", "GT-F004", "GT-F006"]);
  });

  it("keeps placeholders identical in both languages", () => {
    const names = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(",");
    const zhKeys = leaves(zh);
    const mismatched = [...leaves(en)].filter(([k, v]) => zhKeys.has(k) && names(v) !== names(zhKeys.get(k) as string)).map(([k]) => k);
    expect(mismatched).toEqual([]);
  });

  it("shows rule-based incident titles in the viewer's language", async () => {
    const { makeI18n } = await import("../i18n");
    expect(makeI18n("en", () => {}).incidentTitle("R0 容器进程异常退出")).toBe("R0 Container process exited abnormally");
    expect(makeI18n("zh", () => {}).incidentTitle("R10 Application code exception (HTTP 5xx)")).toBe("R10 应用代码异常（HTTP 5xx）");
    expect(makeI18n("zh", () => {}).incidentTitle("Custom incident")).toBe("Custom incident");
  });

  it("formats variables and falls back to English", () => {
    expect(format("{n} min ago", { n: 3 })).toBe("3 min ago");
    expect(translate("zh", "nav.incidents")).toBe("事故");
    expect(translate("en", "nav.incidents")).toBe("Incidents");
  });
});

const ROUTES = {
  "/api/v1/session/me": { body: ME },
  "/api/v1/overview": { body: {
    generated_at: new Date().toISOString(), tasks: { total: 4, failed: 1, running: 0 },
    incidents: { open: 3, by_workflow: { patch_proposed: 1, awaiting_approval: 1, investigating: 1 }, by_severity: { P2: 3 } },
    verified_fixes: 0, simulated_verifications: 2, patches: { proposed: 1, applied_to_lab: 0 },
    security: { denied_24h: 1, executed_after_deny: 0 }, sources: { total: 1, by_state: { connected: 1 } }, runners: { online: 1, real: 0 },
  } },
  "/api/v1/incidents": { body: { items: [] } },
  "/api/v1/integrations": { body: [{ name: "llm", status: "not_configured", detail: {} }] },
  "/api/v1/sources": { body: [] },
};

describe("language switch", () => {
  it("defaults to English and tells the truth about verification", async () => {
    mockFetch(ROUTES);
    renderWithProviders(<App />);
    expect(await screen.findByText(/3 incidents open\./)).toBeInTheDocument();
    expect(screen.getByText(/Nothing verified yet\./)).toBeInTheDocument();
    expect(screen.getByText("Simulated runner.")).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("en");
  });

  it("switches the whole console to Chinese and remembers the choice", async () => {
    mockFetch(ROUTES);
    renderWithProviders(<App />);
    await screen.findByText(/3 incidents open\./);
    fireEvent.click(screen.getAllByRole("button", { name: "中文" })[0]);
    expect(await screen.findByText(/3 个事故未关闭/)).toBeInTheDocument();
    expect(screen.getByText(/尚无已验证的修复/)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "事故" }).length).toBeGreaterThan(0);
    expect(screen.getAllByText("未配置").length).toBeGreaterThan(0);
    await waitFor(() => expect(document.documentElement.lang).toBe("zh-CN"));
    expect(localStorage.getItem("gt-lang")).toBe("zh");
  });

  it("starts in the remembered language", async () => {
    localStorage.setItem("gt-lang", "zh");
    mockFetch({ "/api/v1/session/me": { status: 401, body: { error: { code: "unauthorized", message: "no" } } } });
    renderWithProviders(<App />);
    expect(await screen.findByRole("heading", { name: "登录 GhostTrace" })).toBeInTheDocument();
    expect(screen.getByText("API 令牌")).toBeInTheDocument();
  });
});

describe("patch diagnosis basis label", () => {
  it("names the validated LLM hypothesis and its frame role, or the rules", async () => {
    const { basisLabel } = await import("../pages/Repair");
    const { translate } = await import("../i18n");
    const en = (key: Parameters<typeof translate>[1], vars?: Record<string, string | number>) => translate("en", key, vars);
    const zh = (key: Parameters<typeof translate>[1], vars?: Record<string, string | number>) => translate("zh", key, vars);
    expect(basisLabel({ source: "llm", hypothesis_id: "llm_001", frame_role: "raising frame" }, en))
      .toBe("LLM diagnosis llm_001 · validated, raising frame");
    expect(basisLabel({ source: "llm", hypothesis_id: "llm_002", frame_role: "direct caller" }, en))
      .toContain("direct caller of the raising frame");
    expect(basisLabel({ source: "rules", hypothesis_id: "hyp_r10" }, zh)).toBe("规则诊断 hyp_r10");
    expect(basisLabel(undefined, en)).toBe("not recorded");
  });
});
