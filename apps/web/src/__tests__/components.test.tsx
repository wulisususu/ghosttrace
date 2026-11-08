import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Span } from "../api/hooks";
import { DiffViewer, parseDiff } from "../components/DiffViewer";
import { layoutSpans } from "../components/TraceWaterfall";
import { ConfirmButton, SourceTag, StatusBadge } from "../components/ui";

const DIFF = `diff --git a/src/app/repo.py b/src/app/repo.py
--- a/src/app/repo.py
+++ b/src/app/repo.py
@@ -76,3 +76,3 @@ def build_order_view(row):
     "currency": row["currency"],
-    "shipping_status": row["shipping_status"],
+    "shipping_status": row["tracking_status"],
     "carrier": row["carrier"],
`;

describe("status semantics", () => {
  it("never relies on colour alone", () => {
    render(<StatusBadge status="restore_failed" />);
    const badge = screen.getByText("restore failed").parentElement as HTMLElement;
    expect(badge.textContent).toContain("✕");
  });

  it("labels simulated runs explicitly", () => {
    render(<SourceTag sourceType="live_execution" executionMode="simulated" />);
    expect(screen.getByText("SIMULATED")).toBeInTheDocument();
    expect(screen.getByText("live execution")).toBeInTheDocument();
  });
});

describe("DiffViewer", () => {
  it("parses files, line numbers and counts", () => {
    const [file] = parseDiff(DIFF);
    expect(file.path).toBe("src/app/repo.py");
    expect(file.additions).toBe(1);
    expect(file.deletions).toBe(1);
    expect(file.lines.find((l) => l.kind === "add")?.newNo).toBe(77);
    expect(file.lines.find((l) => l.kind === "del")?.oldNo).toBe(77);
  });

  it("filters to changed lines and by search text", () => {
    render(<DiffViewer diff={DIFF} />);
    expect(document.querySelectorAll('tr[data-kind="ctx"]').length).toBe(2);
    fireEvent.click(screen.getByLabelText(/changed lines only/));
    expect(document.querySelectorAll('tr[data-kind="ctx"]').length).toBe(0);
    fireEvent.change(screen.getByPlaceholderText("Search in diff…"), { target: { value: "tracking" } });
    expect(document.querySelectorAll('tr[data-kind="add"]').length).toBe(1);
    expect(document.querySelectorAll('tr[data-kind="del"]').length).toBe(0);
  });
});

describe("ConfirmButton", () => {
  it("requires a second click and blocks double submission", async () => {
    let resolve: () => void = () => {};
    const action = vi.fn(() => new Promise<void>((r) => { resolve = r; }));
    render(<ConfirmButton label="Apply to lab" onConfirm={action} />);
    fireEvent.click(screen.getByText("Apply to lab"));
    expect(action).not.toHaveBeenCalled();
    const confirm = screen.getByText("Confirm apply to lab");
    fireEvent.click(confirm);
    fireEvent.click(screen.getByText("Working…"));
    expect(action).toHaveBeenCalledTimes(1);
    resolve();
    await waitFor(() => expect(screen.getByText("Apply to lab")).toBeInTheDocument());
  });
});

describe("trace layout", () => {
  it("orders children under parents by start time", () => {
    const span = (id: string, parent: string | null, start: number, end: number): Span => ({
      span_id: id, parent_span_id: parent, service: "s", name: id, kind: "server", started_at: new Date(start).toISOString(),
      ended_at: new Date(end).toISOString(), duration_ms: end - start, status: "ok", http_status: 200, tool_name: null,
      error_class: null, event_id: id, source_type: "live_execution", exceptions: [],
    });
    const rows = layoutSpans([span("c2", "root", 30, 40), span("root", null, 0, 100), span("c1", "root", 10, 20)]);
    expect(rows.map((r) => r.span.span_id)).toEqual(["root", "c1", "c2"]);
    expect(rows[1].depth).toBe(1);
    expect(rows[0].width).toBe(100);
  });
});
