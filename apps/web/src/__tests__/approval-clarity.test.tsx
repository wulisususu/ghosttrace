import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { DiffViewer } from "../components/DiffViewer";
import { Timeline } from "../components/Timeline";
import { DiagnosisSummary } from "../pages/Incidents";
import type { Diagnosis } from "../api/hooks";
import { ME, mockFetch, renderWithProviders } from "./helpers";

// Spec console-approval-clarity: what the owner checks before approving must be fully visible.
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const ID = "3240230d-ad41-472d-abcf-3fb7687495cd";
const DIGEST = "sha256:2992666fb9203e804453864eca4e7f06f4875babd2a5285e4c4f3cdae5d773c7";
const DIFF = `diff --git a/src/support_target/order_api/repository.py b/src/support_target/order_api/repository.py
--- a/src/support_target/order_api/repository.py
+++ b/src/support_target/order_api/repository.py
@@ -76,7 +76,7 @@ def build_order_view(row: RowMapping) -> dict[str, Any]:
         "status": row["status"],
         "total_amount": str(row["total_amount"]),
         "currency": row["currency"],
-        "shipping_status": row["shipping_status"],
+        "shipping_status": row["tracking_status"],
         "carrier": row["carrier"],
         "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
     }
`;
const PATCH = {
  id: ID, incident_id: "0f7e546e-0d3d-4790-a1bf-f97242270bf8", diagnosis_id: "d", target_id: "t", version: 1, status: "proposed",
  source_commit: "4eb65f20e30d33b8091f394c3df5b99c1448d4db", diff_digest: DIGEST, diff_text: DIFF,
  files: ["src/support_target/order_api/repository.py"], stats: { additions: 1, deletions: 1 }, risk: { violations: [] },
  risk_level: "none", model_provenance: { generated_by: "llm" }, prompt_version: "patch-v2", rationale: "read the selected column",
  row_version: 1, created_at: "2026-11-23T01:35:00Z",
};
const VERIFIED = [{ id: "v1", patch_id: ID, result: "PASSED", verified: true, execution_mode: "real", reasons: [],
  before: {}, after: {}, regression: {}, created_at: "2026-11-23T01:35:10Z" }];
const APPROVAL = {
  id: "a1", patch_id: ID, target_id: "t", verification_id: "v1", actor_id: "approver", decision: "approved", scope: "apply_to_lab",
  baseline_sha: PATCH.source_commit, patch_digest: DIGEST, patch_version: 1, comment: null, status: "consumed",
  created_at: "2026-11-23T01:39:48Z", expires_at: "2026-11-23T01:54:48Z", consumed_at: "2026-11-23T01:40:20Z", consumed_by_job: "j",
};

function routes(approvals: unknown[]) {
  return mockFetch({
    "/api/v1/session/me": { body: ME }, [`/api/v1/patches/${ID}`]: { body: PATCH },
    [`/api/v1/patches/${ID}/verifications`]: { body: VERIFIED }, [`/api/v1/patches/${ID}/approvals`]: { body: approvals },
  });
}

describe("patch approval clarity", () => {
  it("shows the full digest, and the approve confirmation binds the same full value", async () => {
    const calls = routes([]);
    renderWithProviders(<App />, `/patches/${ID}`);
    await waitFor(() => expect(screen.getAllByTestId("digest").map((d) => d.textContent)).toContain(DIGEST));
    fireEvent.click(screen.getByText("Approve for lab"));
    const confirm = screen.getByRole("group", { name: /approve for lab/i });
    expect(within(confirm).getByTestId("digest").textContent).toBe(DIGEST);
    fireEvent.click(within(confirm).getByText(/^Confirm/));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "POST")).toBe(true));
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body)).patch_digest).toBe(DIGEST);
  });

  it("labels decision time, expiry and consumption separately and shows the bound digest in full", async () => {
    routes([APPROVAL]);
    renderWithProviders(<App />, `/patches/${ID}`);
    const row = await screen.findByTestId("approval-row");
    const text = row.textContent ?? "";
    const at = (iso: string) => {
      const d = new Date(iso);
      const pad = (n: number) => String(n).padStart(2, "0");
      return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    };
    expect(text).toMatch(new RegExp(`decided \\S+ ${at(APPROVAL.created_at)}`));
    expect(text).toMatch(new RegExp(`expires \\S+ ${at(APPROVAL.expires_at)}`));
    expect(text).toMatch(new RegExp(`consumed \\S+ ${at(APPROVAL.consumed_at)}`));
    expect(within(row).getByTestId("digest").textContent).toBe(DIGEST);
  });

  it("copy reports failure honestly when the clipboard is unavailable", async () => {
    routes([]);
    vi.stubGlobal("navigator", { ...navigator, clipboard: undefined });
    renderWithProviders(<App />, `/patches/${ID}`);
    await screen.findAllByTestId("digest");
    fireEvent.click(screen.getByText("Copy"));
    expect(await screen.findByText("Copy failed: select the value")).toBeInTheDocument();
  });
});

describe("timeline audit items", () => {
  it("renders approval and lab apply entries from the server, with the approved digest", () => {
    renderWithProviders(<Timeline items={[
      { at: "2026-11-23T01:39:48Z", kind: "approval", title: "Patch v1 approved by approver", source: "approver", ref: "audit:41",
        detail: { action: "approval.approved", decision: "approved", patch_digest: DIGEST } },
      { at: "2026-11-23T01:41:00Z", kind: "lab_apply", title: "Lab apply health_verified → business_recovered", source: "ghosttrace:runner",
        ref: "audit:47", detail: { action: "lab_apply.business_recovered", decision: "business_recovered" } },
    ]} />);
    expect(screen.getByText("Patch v1 approved by approver")).toBeInTheDocument();
    expect(screen.getByText("Lab apply health_verified → business_recovered")).toBeInTheDocument();
    expect(screen.getByTestId("digest").textContent).toBe(DIGEST);
  });
});

describe("audit refs, raw diff, rule evidence vs LLM agreement", () => {
  it("shows the audit sequence of each server item", () => {
    renderWithProviders(<Timeline items={[
      { at: "2026-11-23T02:07:45Z", kind: "patch", title: "Patch v1 proposed", source: "operator", ref: "audit:1301",
        detail: { action: "patch.created", decision: "proposed" } },
    ]} />);
    expect(screen.getByTestId("timeline-ref").textContent).toBe("audit:1301");
  });

  it("raw view shows the exact stored text the digest is computed over, git headers included", () => {
    const stored = DIFF.replace("--- a/", "index 8d443eb..2abae8d 100644\n--- a/");
    renderWithProviders(<DiffViewer diff={stored} />);
    expect(screen.queryByTestId("raw-diff")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Raw" }));
    expect(screen.getByTestId("raw-diff").textContent).toBe(stored);
    fireEvent.click(screen.getByRole("button", { name: "Table" }));
    expect(screen.queryByTestId("raw-diff")).toBeNull();
  });

  it("keeps rule evidence and LLM agreement apart: partial with agreement shows both and the missing evidence", () => {
    const d = {
      id: "d1", incident_id: "i1", revision: 1, assessment: "partial", category: "application.code_exception",
      generated_by: "rules_and_llm", status: "ready_for_reproduction", candidates: [], supporting_evidence_ids: [],
      contradicting_evidence_ids: [], missing_evidence: [], observed_impact: {}, potential_impact: {}, rule_versions: {},
      time_confidence: "trusted", context_truncated: false, window_start: null, window_end: null, summary: null,
      created_at: "2026-11-23T02:07:00Z", llm: { status: "ok", agreement: "agrees_with_rules" },
      hypotheses: [{ id: "hyp_001", source: "rules", rule_id: "R10", summary: "s", support_level: "medium", code_location: {},
        supporting_evidence_ids: [], contradicting_evidence_ids: [],
        missing_evidence: ["same-trace upstream failure (tool/task) confirming customer impact"] }],
    } as unknown as Diagnosis;
    renderWithProviders(<DiagnosisSummary d={d} />);
    const box = screen.getByTestId("evidence-vs-agreement");
    expect(box.textContent).toContain("Rule evidence");
    expect(box.textContent).toContain("top rule R10: support");
    expect(box.textContent).toContain("same-trace upstream failure (tool/task) confirming customer impact");
    expect(box.textContent).toContain("agrees_with_rules");
    expect(box.textContent).toContain("points at the same code location");
  });
});
