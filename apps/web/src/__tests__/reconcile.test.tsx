import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReconcileCard } from "../components/ReconcileCard";
import { RecoveryCard, type Recovery } from "../components/RecoveryCard";
import { ME, mockFetch, renderWithProviders } from "./helpers";

// Spec incident-workflow-reconciliation: shapes from the lab-host audit of 2026-11-25.
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const DIGEST = "sha256:" + "a".repeat(64);
const PLAN = {
  generated_at: "2026-11-25T08:00:00Z",
  plan_digest: DIGEST,
  incidents: [
    { incident_id: "f1007871-0000-0000-0000-000000000000", row_version: 9, workflow_status: "awaiting_approval", category: "application.code_exception",
      klass: "RH", action: "cancelled", reason: "reconciled: the recovery gate passed on /health successes under the rule before fb2fdb0", attribution: null },
    { incident_id: "dec2d775-0000-0000-0000-000000000000", row_version: 6, workflow_status: "patch_proposed", category: "dependency.connection_refused",
      klass: "RB", action: "resolved", reason: "reconciled: business recovered, but not by a patch of this incident", attribution: "other_run" },
  ],
  patches: [{ patch_id: "9181ed7b-0000-0000-0000-000000000000", incident_id: "cba93b58-0000-0000-0000-000000000000", version: 1,
    row_version: 3, action: "proposed", approvals: [{ id: "x", status: "revoked" }] }],
  counts: { resolved: 1, cancelled: 1, skipped: 0, patches_to_proposed: 1 },
};

describe("reconciliation plan card", () => {
  it("shows the plan with its reasons and lets an admin apply exactly that digest", async () => {
    const calls = mockFetch({
      "/api/v1/session/me": { body: ME },
      "/api/v1/reconciliation/incidents": { body: PLAN },
      "/api/v1/reconciliation/incidents:apply": { body: { plan_digest: DIGEST, incidents: [], patches: [] } },
    });
    renderWithProviders(<ReconcileCard />);
    expect(await screen.findByText(/business recovered, but not by a patch/)).toBeInTheDocument();
    expect(screen.getByText(/rule before fb2fdb0/)).toBeInTheDocument();
    expect(screen.getByText("approved_for_lab → proposed")).toBeInTheDocument();
    expect(screen.getByText(DIGEST)).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Apply this plan" }));
    await user.click(await screen.findByRole("button", { name: /confirm/i }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith(":apply"))).toBe(true));
    const call = calls.find((c) => c.url.endsWith(":apply"))!;
    expect(JSON.parse(String(call.init?.body))).toEqual({ plan_digest: DIGEST });
    expect((call.init?.headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();
  });

  it("is read-only for operators", async () => {
    mockFetch({ "/api/v1/session/me": { body: { ...ME, roles: ["viewer", "operator"] } }, "/api/v1/reconciliation/incidents": { body: PLAN } });
    renderWithProviders(<ReconcileCard />);
    expect(await screen.findByText(/business recovered, but not by a patch/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply this plan" })).not.toBeInTheDocument();
  });

  it("is hidden for viewers and never asks for the plan", async () => {
    const calls = mockFetch({ "/api/v1/session/me": { body: { ...ME, roles: ["viewer"] } } });
    renderWithProviders(<ReconcileCard />);
    await waitFor(() => expect(calls.some((c) => c.url === "/api/v1/session/me")).toBe(true));
    expect(screen.queryByText("Workflow reconciliation")).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("reconciliation"))).toBe(false);
  });
});

describe("recovery evidence card", () => {
  const legacy: Recovery = {
    evidence: "health_check_legacy", attribution: null,
    alerts: [{ alert_id: "a1", rule_id: "R10", state: "resolved", evidence: "health_check_legacy", failed_operation: "route:/orders/1001",
      recovery_operation: null, recovery_event_id: "e1", recovered_at: "2026-11-12T09:04:56Z", attribution: null, attribution_ref: {} }],
  };

  it("explains the old health-check rule and the reconciliation that followed", () => {
    renderWithProviders(<RecoveryCard recovery={legacy} transitions={[{ from: "awaiting_approval", to: "cancelled", actor_id: "ghosttrace:reconcile",
      reason: "reconciled: the recovery gate passed on /health successes", basis: { reconcile: true, class: "RH", requested_by: "admin" },
      at: "2026-11-26T10:00:00Z" }]} />);
    expect(screen.getAllByText("Health check only (old rule)").length).toBeGreaterThan(0);
    expect(screen.getByText(/is not evidence that the failing operation works/)).toBeInTheDocument();
    expect(screen.getByTestId("reconciled")).toHaveTextContent("awaiting_approval → cancelled");
    expect(screen.getByTestId("reconciled")).toHaveTextContent("RH");
    expect(screen.getByText(/requested by admin/)).toBeInTheDocument();
  });

  it("names another run's recovery, in Chinese", () => {
    const other: Recovery = { evidence: "business", attribution: "other_run", alerts: [{ ...legacy.alerts![0], evidence: "business",
      recovery_operation: "tool:track_shipping", attribution: "other_run", attribution_ref: { kind: "lab_apply", incident_id: "3e9cfc17-0000" } }] };
    renderWithProviders(<RecoveryCard recovery={other} transitions={[]} />, "/", "zh");
    expect(screen.getAllByText("在其他轮次中恢复").length).toBeGreaterThan(0);
    expect(screen.getByText(/不是本事故补丁所致/)).toBeInTheDocument();
  });

  it("keeps a patch fix apart from natural recovery", () => {
    // The language choice persists in localStorage; the previous test switched to Chinese.
    renderWithProviders(<RecoveryCard recovery={{ evidence: "business", attribution: "own_patch", alerts: [] }} transitions={[]} />, "/", "en");
    expect(screen.getByText("Fixed by this incident's patch")).toBeInTheDocument();
    cleanup();
    renderWithProviders(<RecoveryCard recovery={{ evidence: "business", attribution: "natural", alerts: [] }} transitions={[]} />, "/", "en");
    expect(screen.getByText("Recovered without a patch")).toBeInTheDocument();
  });
});
