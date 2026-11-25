import { describe, expect, it } from "vitest";
import type { Approval, Diagnosis, Experiment, IncidentDetail, Patch, Reproduction, Verification } from "../api/hooks";
import { deriveSteps, nextStep, pickExperiment, producedBy, type GuideInput, type LabApply, type StepId } from "../lib/guide";

const T0 = "2026-11-22T10:00:00Z";
const incident = { id: "inc-1", target_id: "tgt-1", first_seen: T0, severity: "P2", category: "application.code_exception",
  workflow_status: "detected" } as unknown as IncidentDetail;
const exp = (o: Partial<Experiment>) => ({ id: "exp-1", target_id: "tgt-1", created_at: "2026-11-22T09:58:00Z",
  scenario_id: "GT-F001", status: "running", execution_mode: "real", ...o }) as Experiment;
const diag = (o: Partial<Diagnosis>) => ({ id: "dg-1", revision: 1, assessment: "supported", generated_by: "rules_only",
  llm: {}, created_at: T0, ...o }) as unknown as Diagnosis;
const repro = (o: Partial<Reproduction>) => ({ id: "rp-1", status: "completed", result: "reproduced", execution_mode: "real",
  mode: "live_execution", created_at: T0, ...o }) as unknown as Reproduction;
const patch = (o: Partial<Patch>) => ({ id: "pt-1", status: "proposed", risk_level: "low", model_provenance: { generated_by: "llm" },
  created_at: T0, ...o }) as unknown as Patch;
const verification = (o: Partial<Verification>) => ({ id: "vf-1", status: "completed", result: "PASSED", execution_mode: "real",
  verified: true, created_at: T0, ...o }) as unknown as Verification;
const approval = (o: Partial<Approval>) => ({ id: "ap-1", status: "active", actor_id: "approver-1", created_at: T0, ...o }) as unknown as Approval;
const apply = (o: Partial<LabApply>) => ({ id: "la-1", status: "business_recovered", created_at: T0, ...o }) as unknown as LabApply;

const EMPTY: GuideInput = { incident: null, experiments: [], diagnoses: [], reproductions: [], patches: [], verifications: [],
  approvals: [], applies: [] };
const full: GuideInput = { incident, experiments: [exp({})], diagnoses: [diag({})], reproductions: [repro({})],
  patches: [patch({})], verifications: [verification({})], approvals: [approval({ status: "consumed" })], applies: [apply({})] };

function state(input: Partial<GuideInput>, id: StepId) {
  return deriveSteps({ ...full, ...input }).find((s) => s.id === id)!;
}

describe("guided demo derivation", () => {
  it("starts at the Fault Lab when nothing exists", () => {
    const steps = deriveSteps(EMPTY);
    expect(steps.map((s) => s.state)).toEqual(["not_started", "not_started", "not_started", "not_started", "not_started",
      "not_started", "not_started", "not_started"]);
    expect(nextStep(steps)?.id).toBe("inject");
    expect(steps[0].link).toBe("/lab");
  });

  it("a complete real loop ends with every step good and no next step", () => {
    const steps = deriveSteps(full);
    expect(steps.map((s) => s.state)).toEqual(["real", "done", "done", "real", "done", "verified", "done", "real"]);
    expect(nextStep(steps)).toBeUndefined();
  });

  it("links the experiment only by target and time", () => {
    const later = exp({ id: "exp-late", created_at: "2026-11-22T10:05:00Z" });
    const other = exp({ id: "exp-other", target_id: "tgt-2" });
    expect(pickExperiment(incident, [later, other])).toBeUndefined();
    expect(pickExperiment(incident, [later, other, exp({ id: "exp-ok" })])?.id).toBe("exp-ok");
    expect(state({ experiments: [exp({})] }, "inject").note).toBe("linkedByTime");
    expect(state({ experiments: [exp({ execution_mode: "simulated" })] }, "inject")).toMatchObject(
      { state: "simulated", why: "simulatedRun", note: "linkedByTime" });
  });

  it("an incident without a lab experiment does not send the user back to inject", () => {
    const steps = deriveSteps({ ...EMPTY, incident });
    expect(steps[0].state).toBe("not_started");
    expect(nextStep(steps)?.id).toBe("diagnose");
  });

  it.each([
    [{ status: "running", execution_mode: "simulated" }, "simulated"],
    [{ status: "preparing" }, "in_progress"],
    [{ status: "restore_failed" }, "failed"],
    [{ status: "needs_attention" }, "attention"],
  ])("inject %o → %s", (o, expected) => {
    expect(state({ experiments: [exp(o as Partial<Experiment>)] }, "inject").state).toBe(expected);
  });

  it.each([
    [{ assessment: "insufficient_evidence" }, "attention"],
    [{ assessment: "partial" }, "attention"],
    [{ assessment: "contradicted" }, "failed"],
  ])("diagnosis %o → %s", (o, expected) => {
    expect(state({ diagnoses: [diag(o as Partial<Diagnosis>)] }, "diagnose").state).toBe(expected);
  });

  it("uses the latest diagnosis revision and says who produced it", () => {
    const steps = deriveSteps({ ...full, diagnoses: [diag({ id: "dg-old", revision: 1, assessment: "contradicted" }),
      diag({ id: "dg-new", revision: 2 })] });
    expect(steps[2].state).toBe("done");
    expect(steps[2].facts.find((f) => f.label === "guide.f.diagnosis")?.value).toBe("dg-new");
    expect(producedBy(diag({ generated_by: "rules_and_llm", llm: { agreement: "agrees_with_rules" } }))).toBe("rules_and_llm");
    expect(producedBy(diag({ generated_by: "rules_and_llm", llm: { agreement: "different_location" } }))).toBe("rules_only");
    expect(producedBy(diag({ generated_by: "llm_assisted", llm: { agreement: "rules_insufficient" } }))).toBe("llm_assisted");
  });

  it.each([
    [{ execution_mode: "simulated" }, "simulated"],
    [{ status: "running", result: "NOT_RUN" }, "in_progress"],
    [{ result: "flaky" }, "attention"],
    [{ result: "not_reproduced" }, "attention"],
    [{ status: "failed", result: "blocked" }, "failed"],
  ])("reproduction %o → %s", (o, expected) => {
    expect(state({ reproductions: [repro(o as Partial<Reproduction>)] }, "reproduce").state).toBe(expected);
  });

  it("a simulated reproduction or apply says why it proves nothing", () => {
    expect(state({ reproductions: [repro({ execution_mode: "simulated" })] }, "reproduce").why).toBe("simulatedRun");
    expect(state({ applies: [apply({ status: "simulated" })] }, "apply").why).toBe("simulatedRun");
    expect(state({}, "reproduce").why).toBeUndefined();
  });

  it("a patch refused by the policy gates is failed; superseded patches are skipped", () => {
    expect(state({ patches: [patch({ status: "failed" })] }, "patch").state).toBe("failed");
    const steps = deriveSteps({ ...full, patches: [patch({ id: "pt-new", status: "superseded", created_at: "2026-11-22T11:00:00Z" }),
      patch({ id: "pt-live" })] });
    expect(steps[4].link).toBe("/patches/pt-live");
  });

  it("verified only when the API says verified; a simulated PASSED is simulated", () => {
    expect(state({ verifications: [verification({ execution_mode: "simulated", verified: false })] }, "verify")).toMatchObject(
      { state: "simulated", why: "simulatedPass" });
    expect(state({ verifications: [verification({ verified: false })] }, "verify")).toMatchObject(
      { state: "attention", why: "passedNotVerified" });
    expect(state({ verifications: [verification({ result: "FAILED", verified: false })] }, "verify").state).toBe("failed");
    expect(state({ verifications: [verification({ result: "BLOCKED", verified: false })] }, "verify").state).toBe("failed");
    expect(state({ verifications: [verification({ status: "running", result: "NOT_RUN", verified: false })] }, "verify").state)
      .toBe("in_progress");
  });

  it("approval waits for a human and is never implied", () => {
    expect(state({ approvals: [] }, "approve")).toMatchObject({ state: "waiting", why: "humanOnly" });
    expect(state({ approvals: [approval({ status: "expired" })] }, "approve").state).toBe("waiting");
    expect(state({ approvals: [approval({ status: "rejected" })] }, "approve").state).toBe("failed");
    expect(state({ approvals: [], applies: [] }, "apply").state).toBe("not_started");
    expect(state({ applies: [] }, "apply")).toMatchObject({ state: "waiting", why: "applyReady" });
  });

  it.each([
    [{ status: "health_verified" }, "in_progress"],
    [{ status: "simulated" }, "simulated"],
    [{ status: "rolled_back" }, "failed"],
    [{ status: "aborted" }, "failed"],
    [{ status: "needs_attention" }, "attention"],
  ])("apply %o → %s (only business_recovered is real)", (o, expected) => {
    expect(state({ applies: [apply(o as Partial<LabApply>)] }, "apply").state).toBe(expected);
  });

  it("the next step is the first that has not ended well", () => {
    const steps = deriveSteps({ ...full, verifications: [verification({ execution_mode: "simulated", verified: false })],
      approvals: [], applies: [] });
    expect(nextStep(steps)?.id).toBe("verify");
  });
});
