import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ME, mockFetch, renderWithProviders } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const OVERVIEW_EMPTY = {
  generated_at: new Date().toISOString(), tasks: { total: 0 }, incidents: { open: 0, by_workflow: {}, by_severity: {} },
  verified_fixes: 0, simulated_verifications: 0, patches: { proposed: 0, applied_to_lab: 0 },
  security: { denied_24h: 0, executed_after_deny: 0 }, sources: { total: 0, by_state: {} }, runners: { online: 0, real: 0 },
};

describe("App", () => {
  it("shows the login form when there is no session", async () => {
    mockFetch({ "/api/v1/session/me": { status: 401, body: { error: { code: "unauthorized", message: "no" } } } });
    renderWithProviders(<App />);
    expect(await screen.findByText("Sign in to GhostTrace")).toBeInTheDocument();
  });

  it("applies the stored theme on the login page too (it renders without the Layout)", async () => {
    // A storage double: the stored choice is "dark" (the real browser case is covered by e2e/pages.spec.ts).
    const store: Record<string, string> = { "gt-theme": "dark" };
    vi.stubGlobal("localStorage", { getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => { store[k] = v; },
      removeItem: (k: string) => { delete store[k]; } });
    document.documentElement.removeAttribute("data-theme");
    mockFetch({ "/api/v1/session/me": { status: 401, body: { error: { code: "unauthorized", message: "no" } } } });
    renderWithProviders(<App />);
    expect(await screen.findByTestId("login")).toBeInTheDocument();
    await waitFor(() => expect(document.documentElement.getAttribute("data-theme")).toBe("dark")); // passive effect
    document.documentElement.removeAttribute("data-theme");
  });

  it("shows an honest empty dashboard, never placeholder numbers", async () => {
    mockFetch({
      "/api/v1/session/me": { body: ME }, "/api/v1/overview": { body: OVERVIEW_EMPTY },
      "/api/v1/incidents": { body: { items: [] } }, "/api/v1/integrations": { body: [] }, "/api/v1/sources": { body: [] },
    });
    renderWithProviders(<App />);
    expect(await screen.findByText("No target has reported telemetry yet")).toBeInTheDocument();
    expect(await screen.findByText("No data source has reported yet")).toBeInTheDocument();
  });

  it("renders incidents from the API and shows API errors with request ids", async () => {
    mockFetch({
      "/api/v1/session/me": { body: ME },
      "/api/v1/incidents": { body: { items: [{ id: "11111111-2222-3333-4444-555555555555", title: "R10 Application code exception (HTTP 5xx)",
        severity: "P2", state: "open", workflow_status: "investigating", category: "application.code_exception",
        first_seen: new Date().toISOString(), last_seen: new Date().toISOString(), alert_count: 2, reopen_count: 0,
        trace_id: "a".repeat(32), task_id: "task_1", target_id: null, row_version: 2, data_reliability: { worst_state: "connected" } }] } },
    });
    renderWithProviders(<App />, "/incidents");
    // Rendered twice (phone cards + table); the table row carries every column.
    const links = await screen.findAllByText("R10 Application code exception (HTTP 5xx)");
    const row = links.map((l) => l.closest("tr")).find(Boolean) as HTMLElement;
    expect(within(row).getByText("investigating")).toBeInTheDocument();
    expect(within(row).getByText("P2")).toBeInTheDocument();
  });

  it("surfaces backend refusals instead of pretending success", async () => {
    const calls = mockFetch({
      "/api/v1/session/me": { body: ME },
      "/api/v1/lab/scenarios": { body: [{ id: "GT-F001", title: "Order API code exception", service: "order-api", kind: "code_patch",
        default_ttl_seconds: 1800, max_ttl_seconds: 1800, ready: true, blockers: [], execution: "simulated" }] },
      "/api/v1/lab/experiments": (init) => init?.method === "POST"
        ? { status: 409, body: { error: { code: "experiment_running", message: "restore it first" }, request_id: "req_9" } }
        : { body: [] },
    });
    renderWithProviders(<App />, "/lab");
    fireEvent.click(await screen.findByText("Inject"));
    fireEvent.click(screen.getByText("Confirm inject"));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("experiment_running: restore it first"));
    const post = calls.find((c) => c.init?.method === "POST");
    expect((post?.init?.headers as Record<string, string>)["Idempotency-Key"]).toMatch(/^ui-/);
  });

  it("never requests LLM analysis when no model is configured", async () => {
    const id = "11111111-2222-3333-4444-555555555555";
    const calls = mockFetch({
      "/api/v1/session/me": { body: ME },
      "/api/v1/integrations": { body: [{ name: "llm", status: "not_configured", detail: {} }] },
      [`/api/v1/incidents/${id}`]: { body: { id, title: "R10 Application code exception (HTTP 5xx)", severity: "P2", state: "open",
        workflow_status: "investigating", category: "application.code_exception", first_seen: new Date().toISOString(),
        last_seen: new Date().toISOString(), alert_count: 1, reopen_count: 0, trace_id: null, task_id: null, target_id: null,
        row_version: 1, data_reliability: {} } },
      [`/api/v1/incidents/${id}/diagnoses`]: (init) => init?.method === "POST"
        ? { status: 202, body: { job_id: "job-1", status: "queued" } } : { body: [] },
      "/api/v1/jobs/job-1": { body: { id: "job-1", kind: "diagnosis", status: "queued", attempts: 0 } },
    });
    renderWithProviders(<App />, `/incidents/${id}`);
    const toggle = await screen.findByLabelText("LLM not configured");
    expect(toggle).toBeDisabled();
    expect(toggle).not.toBeChecked();
    fireEvent.click(screen.getByText("Run diagnosis"));
    fireEvent.click(screen.getByText("Confirm run diagnosis"));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "POST")).toBe(true));
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body))).toEqual({ use_llm: false });
  });

  it("only binds an unresolved identity after an operator confirms a candidate", async () => {
    const instance = "99999999-8888-7777-6666-555555555555";
    const calls = mockFetch({
      "/api/v1/session/me": { body: ME },
      "/api/v1/targets": { body: { items: [] } }, "/api/v1/sources": { body: [] }, "/api/v1/integrations": { body: [] },
      "/api/v1/identities/unresolved": { body: { unresolved_events: 2, identities: [{
        namespace: "otel.service_instance", external_id: "support-agent@host-b", event_count: 2,
        suggestions: [{ resource_id: "s-1", display_name: "support-agent", kind: "service", confirmed: false,
          reason: "external ID contains the display name 'support-agent'" }],
        candidates: [{ resource_id: instance, display_name: "support-agent · a1a1a1a1a1a1", kind: "service_instance",
          via: "instance of support-agent" }] }] } },
      "/api/v1/identities:reassociate": { body: { reassociated_events: 2, reprocessed_events: 2, resource_id: instance } },
    });
    renderWithProviders(<App />, "/targets");
    expect(await screen.findByText("2 event(s) wait for an identity.")).toBeInTheDocument();
    expect(screen.getByText("external ID contains the display name 'support-agent'")).toBeInTheDocument();
    expect(calls.some((c) => c.init?.method === "POST")).toBe(false);
    fireEvent.click(screen.getByText("support-agent · a1a1a1a1a1a1"));
    fireEvent.click(screen.getByText("Confirm support-agent · a1a1a1a1a1a1"));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "POST")).toBe(true));
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body))).toEqual(
      { namespace: "otel.service_instance", external_id: "support-agent@host-b", resource_id: instance });
    expect((post?.init?.headers as Record<string, string>)["Idempotency-Key"]).toMatch(/^ui-/);
  });
});
