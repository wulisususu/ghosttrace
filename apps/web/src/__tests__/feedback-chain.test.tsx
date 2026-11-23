import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ME, mockFetch, renderWithProviders } from "./helpers";

// Spec console-approval-clarity R10 (GT-F001 run 6 shape): v1 failed real verification, v2 was written from it.
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const INC = "ee97e7fe-04cc-48d5-a68b-9d2749a7b082";
const V1 = "6d666362-8315-41af-acd1-b79cd878ae0d";
const V2 = "09ae2226-f3fb-433d-8e37-8beb03ffeb11";
const VER1 = "ba071119-dc15-4ea7-91e4-f0ddcb463e24";
const base = {
  incident_id: INC, diagnosis_id: "d", target_id: "t", source_commit: "a561324e502471b32b492d5fbcafa04db2cee673",
  diff_text: "", files: ["src/support_target/order_api/repository.py"], stats: { additions: 1, deletions: 1 },
  risk: { violations: [] }, risk_level: "none", prompt_version: "patch-v2", rationale: null, row_version: 1,
  created_at: "2026-11-23T04:24:14Z",
};
const P1 = { ...base, id: V1, version: 1, status: "superseded", diff_digest: "sha256:" + "f".repeat(64),
  model_provenance: { generated_by: "llm", verification_feedback: [] } };
const P2 = { ...base, id: V2, version: 2, status: "proposed", diff_digest: "sha256:" + "7".repeat(64),
  model_provenance: { generated_by: "llm", verification_feedback: [{ patch_id: V1, version: 1, verification_id: VER1, result: "FAILED" }] } };
const FAILED = { id: VER1, patch_id: V1, result: "FAILED", verified: false, execution_mode: "real",
  reasons: ["the patched build still fails the verification test or replay", "frozen regression suite failed"],
  before: {}, after: {}, regressions: {}, created_at: "2026-11-23T04:24:46Z" };

function routes() {
  return mockFetch({
    "/api/v1/session/me": { body: ME },
    [`/api/v1/patches/${V1}`]: { body: P1 }, [`/api/v1/patches/${V2}`]: { body: P2 },
    [`/api/v1/patches/${V1}/verifications`]: { body: [FAILED] }, [`/api/v1/patches/${V2}/verifications`]: { body: [] },
    [`/api/v1/patches/${V1}/approvals`]: { body: [] }, [`/api/v1/patches/${V2}/approvals`]: { body: [] },
    [`/api/v1/incidents/${INC}/patches`]: { body: [P2, P1] },
    [`/api/v1/verifications/${VER1}`]: { body: FAILED },
  });
}

describe("feedback chain on the patch page", () => {
  it("v2 names the failed real verification of v1 it was written from, with its reasons and links", async () => {
    routes();
    renderWithProviders(<App />, `/patches/${V2}`);
    const item = await screen.findByTestId("feedback-used");
    expect(screen.getByText("Written after a failed real verification")).toBeTruthy();
    await waitFor(() => expect(item.textContent).toContain("frozen regression suite failed"));
    expect(item.textContent).toMatch(/failed/i);
    expect(item.textContent).toMatch(/real/i);
    const hrefs = within(item).getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(expect.arrayContaining([`/patches/${V1}`, `/verifications/${VER1}`]));
    expect(screen.queryByTestId("feedback-read-by")).toBeNull();
  });

  it("v1 says its failure was given to v2, read from v2's recorded provenance", async () => {
    routes();
    renderWithProviders(<App />, `/patches/${V1}`);
    const line = await screen.findByTestId("feedback-read-by");
    expect(line.textContent).toContain("Patch v2");
    expect(within(line).getByRole("link").getAttribute("href")).toBe(`/patches/${V2}`);
    expect(screen.queryByTestId("feedback-used")).toBeNull();
  });

  it("a patch with no feedback either way shows no chain", async () => {
    const lone = { ...P1, id: "11111111-1111-1111-1111-111111111111", version: 1, status: "proposed" };
    mockFetch({
      "/api/v1/session/me": { body: ME }, [`/api/v1/patches/${lone.id}`]: { body: lone },
      [`/api/v1/patches/${lone.id}/verifications`]: { body: [] }, [`/api/v1/patches/${lone.id}/approvals`]: { body: [] },
      [`/api/v1/incidents/${INC}/patches`]: { body: [lone] },
    });
    renderWithProviders(<App />, `/patches/${lone.id}`);
    await screen.findByText("Patch v1");
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByTestId("feedback-chain")).toBeNull();
  });
});
