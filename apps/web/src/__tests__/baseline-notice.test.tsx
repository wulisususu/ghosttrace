import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ME, mockFetch, renderWithProviders } from "./helpers";

// Spec console-approval-clarity R11 (GT-F001 run 7 shape): the TTL restore moved the lab HEAD after verification.
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const INC = "cba93b58-5c5a-4342-8c03-8707581c8718";
const PID = "9181ed7b-ab93-4ea6-85de-fa733eafc2f0";
const BASE = "28f01561b53c9ecf7eef106b55ed51b69f95a4c2";
const RESTORED_HEAD = "a2e0aa7b96e1bc12beb6bb39b93a489557c438b2";
const EXP = { id: "1a802b9e-3e0f-4d09-9805-6b921d177da6", scenario_id: "GT-F001", deadline: "2026-11-23T07:22:13Z" };
const VERIFIED = [{ id: "v1", patch_id: PID, result: "PASSED", verified: true, execution_mode: "real", reasons: [],
  before: {}, after: {}, regressions: {}, created_at: "2026-11-23T06:53:55Z" }];

function patch(status: string, current: boolean) {
  return {
    id: PID, incident_id: INC, diagnosis_id: "d", target_id: "t", version: 1, status, source_commit: BASE,
    diff_digest: "sha256:749bb4c2f15f93ad0e77f93d984a4bf5662239f51b69d26ac4580236e5cbed91", diff_text: "",
    files: ["src/support_target/order_api/repository.py"], stats: { additions: 1, deletions: 1 }, risk: { violations: [] },
    risk_level: "none", model_provenance: { generated_by: "llm" }, prompt_version: "patch-v2", rationale: null, row_version: 2,
    created_at: "2026-11-23T06:53:23Z",
    baseline_state: current
      ? { baseline: BASE, lab_head: BASE, current: true, experiment: { ...EXP, status: "running", restore_reason: null } }
      : { baseline: BASE, lab_head: RESTORED_HEAD, current: false, experiment: { ...EXP, status: "restored", restore_reason: "TTL expired" } },
  };
}

function routes(p: ReturnType<typeof patch>) {
  mockFetch({
    "/api/v1/session/me": { body: ME }, [`/api/v1/patches/${PID}`]: { body: p },
    [`/api/v1/patches/${PID}/verifications`]: { body: VERIFIED }, [`/api/v1/patches/${PID}/approvals`]: { body: [] },
    [`/api/v1/incidents/${INC}/patches`]: { body: [p] },
  });
}

describe("lab baseline on the patch page", () => {
  it("while the experiment runs: shows its deadline and keeps approve enabled", async () => {
    routes(patch("proposed", true));
    renderWithProviders(<App />, `/patches/${PID}`);
    expect((await screen.findByTestId("baseline-deadline")).textContent).toContain("GT-F001");
    expect(screen.queryByTestId("baseline-stale")).toBeNull();
    expect(screen.getByRole("button", { name: "Approve for lab" })).not.toBeDisabled();
  });

  it("after the TTL restore: says so and disables approve", async () => {
    routes(patch("proposed", false));
    renderWithProviders(<App />, `/patches/${PID}`);
    const notice = await screen.findByTestId("baseline-stale");
    expect(notice.textContent).toContain("TTL expired");
    expect(notice.textContent).toContain(RESTORED_HEAD.slice(0, 10));
    expect(notice.textContent).toContain(BASE.slice(0, 10));
    expect(screen.getByRole("button", { name: "Approve for lab" })).toBeDisabled();
    expect(screen.getByTestId("approve-disabled-baseline")).toBeTruthy();
  });

  it("run 7's recorded state (approved_for_lab, approval revoked): apply is disabled", async () => {
    routes(patch("approved_for_lab", false));
    renderWithProviders(<App />, `/patches/${PID}`);
    await screen.findByTestId("baseline-stale");
    expect(screen.getByRole("button", { name: "Apply to lab" })).toBeDisabled();
  });

  it("an applied patch shows no baseline notice (the lab moving on afterwards is expected)", async () => {
    routes(patch("applied_to_lab", false));
    renderWithProviders(<App />, `/patches/${PID}`);
    await screen.findByText("Patch v1");
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByTestId("baseline-stale")).toBeNull();
    expect(screen.queryByTestId("baseline-deadline")).toBeNull();
  });
});

describe("lab baseline on the incident page", () => {
  it("awaiting approval of a patch whose baseline is gone: the notice links to the patch", async () => {
    const p = patch("proposed", false);
    mockFetch({
      "/api/v1/session/me": { body: ME }, "/api/v1/integrations": { body: [] },
      [`/api/v1/incidents/${INC}`]: { body: { id: INC, title: "R10 Application code exception (HTTP 5xx)", severity: "P2", state: "open",
        workflow_status: "awaiting_approval", category: "application.code_exception", first_seen: "2026-11-23T06:52:24Z",
        last_seen: "2026-11-23T06:52:26Z", alert_count: 3, reopen_count: 0, trace_id: null, task_id: null, target_id: null,
        row_version: 9, data_reliability: {} } },
      [`/api/v1/incidents/${INC}/patches`]: { body: [p] }, [`/api/v1/incidents/${INC}/diagnoses`]: { body: [] },
    });
    renderWithProviders(<App />, `/incidents/${INC}`);
    const notice = await screen.findByTestId("baseline-stale");
    expect(notice.textContent).toContain("TTL expired");
    expect(within(notice).getByRole("link").getAttribute("href")).toBe(`/patches/${PID}`);
  });
});
