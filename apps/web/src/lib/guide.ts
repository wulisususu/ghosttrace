/**
 * Guided Demo derivation (spec `.kiro/specs/guided-demo`): the eight steps of the main flow,
 * derived only from what the API reports. Pure, no I/O; the page renders the result.
 *
 * Honesty rules (requirement 2): "real" only for execution_mode = real; "verified" only for
 * verified = true; a simulated PASSED is "simulated"; the apply step is "real" only for
 * business_recovered. Nothing here can turn a missing fact into a success.
 */
import type { Approval, Diagnosis, Experiment, IncidentDetail, Patch, Reproduction, Verification } from "../api/hooks";
import type { Schemas } from "../api/client";

export type LabApply = Schemas["LabApplyOut"];

export type GuideState =
  | "not_started" | "in_progress" | "waiting" | "real" | "simulated" | "verified" | "done" | "attention" | "failed";

export type StepId = "inject" | "detect" | "diagnose" | "reproduce" | "patch" | "verify" | "approve" | "apply";

export const STEP_ORDER: StepId[] = ["inject", "detect", "diagnose", "reproduce", "patch", "verify", "approve", "apply"];

/** A fact shown on a step: `status` values go through the status translator, `id`s are shortened. */
export interface GuideFact { label: string; value: string; kind: "status" | "id" | "text" | "bool" }

export interface GuideStep {
  id: StepId;
  state: GuideState;
  facts: GuideFact[];
  /** Existing console page where this step is inspected or acted on. */
  link: string;
  /** Short reason shown under the badge (an i18n key suffix under `guide.why.`), if any. */
  why?: string;
  /** A standing caveat about how this step was linked (also under `guide.why.`). */
  note?: string;
}

export interface GuideInput {
  incident: IncidentDetail | null;
  experiments: Experiment[];
  diagnoses: Diagnosis[];
  reproductions: Reproduction[];
  patches: Patch[];
  verifications: Verification[];
  approvals: Approval[];
  applies: LabApply[];
}

const GOOD: GuideState[] = ["real", "verified", "done"];

const time = (v: unknown): number => {
  const n = Date.parse(String(v ?? ""));
  return Number.isNaN(n) ? 0 : n;
};
const newest = <T extends { created_at?: unknown }>(rows: T[]): T | undefined =>
  [...rows].sort((a, b) => time(b.created_at) - time(a.created_at))[0];
const fact = (label: string, value: unknown, kind: GuideFact["kind"] = "status"): GuideFact[] =>
  value === undefined || value === null || value === "" ? [] : [{ label, value: String(value), kind }];
const byMode = (mode: string | null | undefined): GuideState => (mode === "real" ? "real" : "simulated");

/** The experiment that preceded the incident on the same target (linked by target and time only). */
export function pickExperiment(incident: IncidentDetail | null, experiments: Experiment[]): Experiment | undefined {
  if (!incident) return newest(experiments);
  const seen = time(incident.first_seen);
  return newest(experiments.filter((e) => e.target_id === incident.target_id && time(e.created_at) <= seen));
}

export function pickPatch(patches: Patch[]): Patch | undefined {
  return newest(patches.filter((p) => p.status !== "superseded")) ?? newest(patches);
}

const LIVE_EXPERIMENT = ["requested", "fault_committed", "preparing", "restore_requested", "restore_committed", "restoring"];

function inject(e: Experiment | undefined): Omit<GuideStep, "id"> {
  if (!e || e.status === "cancelled") return { state: "not_started", facts: [], link: "/lab", why: "injectNone" };
  const facts = [...fact("guide.f.experiment", e.id, "id"), ...fact("guide.f.scenario", e.scenario_id, "text"),
    ...fact("guide.f.status", e.status), ...fact("guide.f.mode", e.execution_mode)];
  const base = { facts, link: "/lab", note: "linkedByTime" };
  if (e.status === "failed" || e.status === "restore_failed") return { ...base, state: "failed" };
  if (e.status === "needs_attention") return { ...base, state: "attention" };
  if (e.status === "running" || e.status === "restored") {
    const state = byMode(e.execution_mode);
    return { ...base, state, why: state === "simulated" ? "simulatedRun" : undefined };
  }
  if (LIVE_EXPERIMENT.includes(e.status)) return { ...base, state: "in_progress" };
  return { ...base, state: "attention" };
}

function detect(i: IncidentDetail | null): Omit<GuideStep, "id"> {
  if (!i) return { state: "not_started", facts: [], link: "/incidents", why: "detectNone" };
  return { state: "done", link: `/incidents/${i.id}?tab=evidence`,
    facts: [...fact("guide.f.incident", i.id, "id"), ...fact("guide.f.severity", i.severity, "text"),
      ...fact("guide.f.category", i.category, "text"), ...fact("guide.f.workflow", i.workflow_status)] };
}

/** Who produced the diagnosis, from generated_by and the RCA agreement. */
export function producedBy(d: Diagnosis): string {
  const agreement = (d.llm ?? {})["agreement"];
  if (d.generated_by === "rules_and_llm" && agreement === "agrees_with_rules") return "rules_and_llm";
  if (d.generated_by === "llm_assisted") return "llm_assisted";
  return "rules_only";
}

function diagnose(i: IncidentDetail | null, rows: Diagnosis[]): Omit<GuideStep, "id"> {
  const d = [...rows].sort((a, b) => b.revision - a.revision)[0];
  const link = i ? `/incidents/${i.id}?tab=diagnosis` : "/incidents";
  if (!d) return { state: "not_started", facts: [], link, why: i ? "diagnoseNone" : undefined };
  const facts = [...fact("guide.f.diagnosis", d.id, "id"), ...fact("guide.f.revision", `r${d.revision}`, "text"),
    ...fact("guide.f.assessment", d.assessment), ...fact("guide.f.producedBy", producedBy(d))];
  const state: GuideState = d.assessment === "supported" ? "done" : d.assessment === "contradicted" ? "failed" : "attention";
  return { state, facts, link: `/diagnoses/${d.id}` };
}

function reproduce(i: IncidentDetail | null, rows: Reproduction[]): Omit<GuideStep, "id"> {
  const r = newest(rows);
  const link = i ? `/incidents/${i.id}?tab=reproductions` : "/reproductions";
  if (!r) return { state: "not_started", facts: [], link, why: i ? "reproduceNone" : undefined };
  const facts = [...fact("guide.f.reproduction", r.id, "id"), ...fact("guide.f.status", r.status),
    ...fact("guide.f.result", r.result), ...fact("guide.f.mode", r.execution_mode), ...fact("guide.f.source", r.mode)];
  if (r.status === "queued" || r.status === "running") return { state: "in_progress", facts, link };
  if (r.status === "completed" && r.result === "reproduced") {
    const state = byMode(r.execution_mode);
    return { state, facts, link, why: state === "simulated" ? "simulatedRun" : undefined };
  }
  if (["flaky", "inconclusive", "not_reproduced"].includes(r.result)) return { state: "attention", facts, link };
  return { state: "failed", facts, link };
}

function patchStep(i: IncidentDetail | null, p: Patch | undefined): Omit<GuideStep, "id"> {
  const link = i ? `/incidents/${i.id}?tab=patches` : "/patches";
  if (!p) return { state: "not_started", facts: [], link, why: i ? "patchNone" : undefined };
  const author = (p.model_provenance ?? {})["generated_by"];
  const facts = [...fact("guide.f.patch", p.id, "id"), ...fact("guide.f.status", p.status),
    ...fact("guide.f.risk", p.risk_level), ...fact("guide.f.author", author === "llm" ? "llm" : author === "human" ? "human" : undefined)];
  if (p.status === "failed" || p.status === "rejected") return { state: "failed", facts, link: `/patches/${p.id}` };
  return { state: "done", facts, link: `/patches/${p.id}` };
}

function verify(p: Patch | undefined, rows: Verification[]): Omit<GuideStep, "id"> {
  const link = p ? `/patches/${p.id}` : "/verifications";
  const v = newest(rows);
  if (!v) return { state: "not_started", facts: [], link, why: p ? "verifyNone" : undefined };
  const facts = [...fact("guide.f.verification", v.id, "id"), ...fact("guide.f.result", v.result),
    ...fact("guide.f.mode", v.execution_mode), ...fact("guide.f.verified", String(Boolean(v.verified)), "bool")];
  const vlink = `/verifications/${v.id}`;
  if (v.status === "queued" || v.status === "running") return { state: "in_progress", facts, link: vlink };
  if (v.verified) return { state: "verified", facts, link: vlink };
  if (v.result === "PASSED" && v.execution_mode === "simulated") return { state: "simulated", facts, link: vlink, why: "simulatedPass" };
  if (v.result === "PASSED") return { state: "attention", facts, link: vlink, why: "passedNotVerified" };
  return { state: "failed", facts, link: vlink };
}

function approve(p: Patch | undefined, rows: Approval[]): Omit<GuideStep, "id"> {
  const link = p ? `/patches/${p.id}` : "/patches";
  const a = newest(rows);
  if (!p) return { state: "not_started", facts: [], link };
  if (!a) return { state: "waiting", facts: [], link, why: "humanOnly" };
  const facts = [...fact("guide.f.approval", a.id, "id"), ...fact("guide.f.status", a.status),
    ...fact("guide.f.approver", a.actor_id, "text")];
  if (a.status === "active" || a.status === "consumed") return { state: "done", facts, link };
  if (a.status === "rejected" || a.status === "revoked") return { state: "failed", facts, link };
  return { state: "waiting", facts, link, why: "humanOnly" };
}

const APPLY_LIVE = ["requested", "committed", "dispatched", "deployed", "health_verified"];

function apply(i: IncidentDetail | null, p: Patch | undefined, approved: boolean, rows: LabApply[]): Omit<GuideStep, "id"> {
  const link = p ? `/patches/${p.id}` : "/patches";
  const a = newest(rows);
  if (!a) return { state: approved ? "waiting" : "not_started", facts: [], link, why: approved ? "applyReady" : undefined };
  const facts = [...fact("guide.f.apply", a.id, "id"), ...fact("guide.f.status", a.status),
    ...fact("guide.f.incidentState", i?.workflow_status)];
  if (a.status === "business_recovered") return { state: "real", facts, link };
  if (a.status === "simulated") return { state: "simulated", facts, link, why: "simulatedRun" };
  if (APPLY_LIVE.includes(a.status)) return { state: "in_progress", facts, link };
  if (a.status === "needs_attention") return { state: "attention", facts, link };
  return { state: "failed", facts, link, why: a.status === "rolled_back" ? "rolledBack" : undefined };
}

export function deriveSteps(input: GuideInput): GuideStep[] {
  const { incident } = input;
  const patch = pickPatch(input.patches);
  const approvalStep = approve(patch, input.approvals);
  const parts: Record<StepId, Omit<GuideStep, "id">> = {
    inject: inject(pickExperiment(incident, input.experiments)),
    detect: detect(incident),
    diagnose: diagnose(incident, input.diagnoses),
    reproduce: reproduce(incident, input.reproductions),
    patch: patchStep(incident, patch),
    verify: verify(patch, input.verifications),
    approve: approvalStep,
    apply: apply(incident, patch, approvalStep.state === "done", input.applies),
  };
  return STEP_ORDER.map((id) => ({ id, ...parts[id] }));
}

/** The first step that has not ended well: where a first-time user should look next. */
export function nextStep(steps: GuideStep[]): GuideStep | undefined {
  // Fault injection is how the demo starts, but an incident detected without a lab experiment
  // (a real failure) needs no injection: once detection is done, the guide moves on.
  const detected = steps.some((s) => s.id === "detect" && GOOD.includes(s.state));
  return steps.find((s) => !GOOD.includes(s.state) && !(detected && s.id === "inject"));
}

export function isGood(state: GuideState): boolean {
  return GOOD.includes(state);
}
