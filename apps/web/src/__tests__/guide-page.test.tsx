import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ME, mockFetch, renderWithProviders } from "./helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const INC = "11111111-2222-3333-4444-555555555555";
const PATCH = "99999999-8888-7777-6666-555555555555";
const T0 = "2026-11-22T10:00:00Z";
const incident = {
  id: INC, title: "R10 Application code exception (HTTP 5xx)", severity: "P2", state: "open", workflow_status: "patch_proposed",
  category: "application.code_exception", first_seen: T0, last_seen: T0, alert_count: 1, reopen_count: 0, trace_id: null,
  task_id: null, target_id: "tgt-1", row_version: 3, data_reliability: {}, alerts: [], transitions: [],
};

function step(id: string): HTMLElement {
  return document.querySelector(`[data-step="${id}"]`) as HTMLElement;
}

describe("Guided demo page", () => {
  it("points a first-time user to the Fault Lab when there is no incident", async () => {
    mockFetch({
      "/api/v1/session/me": { body: ME }, "/api/v1/incidents": { body: { items: [] } }, "/api/v1/lab/experiments": { body: [] },
    });
    renderWithProviders(<App />, "/guide");
    expect(await screen.findByText("No incident yet")).toBeInTheDocument();
    const next = screen.getByText("Next step · Step 1").closest("section") as HTMLElement;
    expect(within(next).getByText("Inject a fault")).toBeInTheDocument();
    expect(within(next).getByRole("link", { name: "Open →" })).toHaveAttribute("href", "/lab");
  });

  it("shows a simulated PASSED as simulated, never verified, and makes verification the next step", async () => {
    mockFetch({
      "/api/v1/session/me": { body: ME },
      "/api/v1/incidents": { body: { items: [incident] } },
      [`/api/v1/incidents/${INC}`]: { body: incident },
      "/api/v1/lab/experiments": { body: [{ id: "exp-1", target_id: "tgt-1", created_at: "2026-11-22T09:59:00Z", scenario_id: "GT-F001",
        status: "running", execution_mode: "real" }] },
      [`/api/v1/incidents/${INC}/diagnoses`]: { body: [{ id: "dg-1", revision: 1, assessment: "supported", generated_by: "rules_and_llm",
        llm: { agreement: "agrees_with_rules" }, created_at: T0 }] },
      [`/api/v1/incidents/${INC}/reproductions`]: { body: [{ id: "rp-1", status: "completed", result: "reproduced",
        execution_mode: "real", mode: "live_execution", created_at: T0 }] },
      [`/api/v1/incidents/${INC}/patches`]: { body: [{ id: PATCH, status: "proposed", risk_level: "low",
        model_provenance: { generated_by: "llm" }, created_at: T0 }] },
      [`/api/v1/patches/${PATCH}/verifications`]: { body: [{ id: "vf-1", status: "completed", result: "PASSED",
        execution_mode: "simulated", verified: false, created_at: T0 }] },
      [`/api/v1/patches/${PATCH}/approvals`]: { body: [] },
      [`/api/v1/patches/${PATCH}/lab-applies`]: { body: [] },
    });
    renderWithProviders(<App />, "/guide");

    const verify = await waitForStep("verify");
    expect(verify).toHaveAttribute("data-state", "simulated");
    // The badge says simulated (dashed shape); no "verified" badge appears anywhere on the step.
    expect(within(verify).getByTitle(/Ran on a simulated runner/)).toHaveTextContent("simulated");
    expect(within(verify).queryByTitle(/attested sandbox run/)).toBeNull();
    expect(within(verify).getByText("No")).toBeInTheDocument(); // verified: No
    expect(within(step("verify")).getByText("PASSED on a simulated runner: not a verified result.")).toBeInTheDocument();
    expect(step("verify")).toHaveAttribute("aria-current", "step");
    expect(step("inject")).toHaveAttribute("data-state", "real");
    expect(within(step("inject")).getByText(/Linked by target and time only/)).toBeInTheDocument();
    expect(within(step("diagnose")).getByText("rules + LLM")).toBeInTheDocument();
    expect(step("reproduce")).toHaveAttribute("data-state", "real");
    expect(step("approve")).toHaveAttribute("data-state", "waiting");
    expect(step("apply")).toHaveAttribute("data-state", "not_started");
    expect(screen.getByText(/never runs, approves or simulates a step/)).toBeInTheDocument();
    // Read-only: no approve button anywhere on the page.
    expect(screen.queryByRole("button", { name: /approve/i })).toBeNull();
  });
});

async function waitForStep(id: string): Promise<HTMLElement> {
  await screen.findByText("Guided demo", { selector: "h1" });
  return await vi.waitFor(() => {
    const el = step(id);
    if (!el || el.getAttribute("data-state") === "not_started") throw new Error("not loaded");
    return el;
  });
}
