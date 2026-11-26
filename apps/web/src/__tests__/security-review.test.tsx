import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { IncidentDetail } from "../api/hooks";
import { SecurityReviewCard } from "../components/SecurityReviewCard";
import { ME, mockFetch, renderWithProviders } from "./helpers";

// Spec historical-alert-reconciliation: incident 383d4deb's shape (two R14 alerts, 2026-11-09).
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const BASE = {
  id: "383d4deb-0000-0000-0000-000000000000", title: "R14 Dangerous tool call blocked", severity: "P1", state: "open",
  workflow_status: "detected", category: "security.blocked_tool", kind: "security", first_seen: "2026-11-09T09:31:22Z",
  last_seen: "2026-11-09T09:32:47Z", resolved_at: null, alert_count: 2, reopen_count: 0, trace_id: null, task_id: null,
  target_id: null, row_version: 1, data_reliability: {}, provenance: "observed",
  alerts: [{ id: "1657cbbb", rule_id: "R14", state: "firing", starts_at: "2026-11-09T09:31:22Z" },
    { id: "f43c4cf4", rule_id: "R14", state: "firing", starts_at: "2026-11-09T09:32:47Z" }],
  transitions: [],
} as unknown as IncidentDetail;

describe("security review card", () => {
  it("lets an approver record the review with a note; alerts read blocked, not executed", async () => {
    const calls = mockFetch({
      "/api/v1/session/me": { body: { ...ME, roles: ["viewer", "approver"] } },
      [`/api/v1/incidents/${BASE.id}/security-review`]: { body: { ...BASE, workflow_status: "contained", state: "acknowledged" } },
    });
    renderWithProviders(<SecurityReviewCard incident={BASE} />, "/", "en");
    expect(await screen.findAllByText("blocked · not executed")).toHaveLength(2);
    const user = userEvent.setup();
    const submit = await screen.findByRole("button", { name: "Record security review" });
    expect(submit).toBeDisabled();
    await user.type(screen.getByRole("textbox"), "checked the deny decisions");
    await user.click(submit);
    await user.click(await screen.findByRole("button", { name: /confirm/i }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/security-review"))).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.url.endsWith("/security-review"))!.init?.body));
    expect(body).toEqual({ expected_version: 1, note: "checked the deny decisions" });
  });

  it("offers no review to an operator, and shows a recorded review as contained, not a fix", async () => {
    mockFetch({ "/api/v1/session/me": { body: { ...ME, roles: ["viewer", "operator"] } } });
    const contained = { ...BASE, workflow_status: "contained", state: "acknowledged",
      transitions: [{ from: "detected", to: "contained", actor_id: "approver", reason: "security review",
        basis: { note: "drill of 2026-11-09", executed_count: 0 }, at: "2026-11-26T10:00:00Z" }] } as unknown as IncidentDetail;
    renderWithProviders(<SecurityReviewCard incident={contained} />, "/", "zh");
    expect(await screen.findByTestId("contained")).toHaveTextContent("drill of 2026-11-09");
    expect(screen.getByText(/已处置不等于修复/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "记录安全复核" })).not.toBeInTheDocument();
  });
});
