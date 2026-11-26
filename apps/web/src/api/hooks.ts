import { useMutation, useQuery, useQueryClient, type UseQueryOptions } from "@tanstack/react-query";
import { get, newIdempotencyKey, post, type Schemas } from "./client";

export type Incident = Schemas["IncidentSummary"];
export type IncidentDetail = Schemas["IncidentDetail"];
export type Diagnosis = Schemas["DiagnosisOut"];
export type Patch = Schemas["PatchOut"];
export type Verification = Schemas["VerificationOut"];
export type Reproduction = Schemas["ReproductionOut"];
export type Task = Schemas["TaskOut"];
export type Trace = Schemas["TraceOut"];
export type Span = Schemas["SpanOut"];
export type Source = Schemas["SourceOut"];
export type Integration = Schemas["IntegrationStatus"];
export type SecurityEvent = Schemas["SecurityEventOut"];
export type AuditRow = Schemas["AuditOut"];
export type Job = Schemas["JobOut"];
export type Runner = Schemas["RunnerOut"];
export type Experiment = Schemas["ExperimentOut"];
export type Approval = Schemas["ApprovalOut"];
export type Target = Schemas["TargetOut"];
export type UnresolvedIdentities = Schemas["UnresolvedIdentities"];
export type UnresolvedIdentity = Schemas["UnresolvedIdentity"];
export type Evidence = Schemas["IncidentEvidenceOut"];
export type TimelineItem = Schemas["TimelineItem"];

export interface Page<T> { items: T[]; next_cursor?: string | null }
export interface Me { actor_id: string; roles: string[]; via: string; csrf_token?: string | null }
export interface Accepted { job_id: string; status: string; resource_id?: string | null }
export type Overview = {
  generated_at: string;
  tasks: Record<string, number>;
  incidents: {
    open: number; by_workflow: Record<string, number>; by_severity: Record<string, number>;
    open_business?: number; security?: { total: number; contained: number; open: number };
  };
  verified_fixes: number;
  simulated_verifications: number;
  patches: { proposed: number; applied_to_lab: number };
  security: { denied_24h: number; executed_after_deny: number };
  sources: { total: number; by_state: Record<string, number> };
  runners: { online: number; real: number };
};
export type Scenario = {
  id: string; title: string; service: string; kind: string; default_ttl_seconds: number;
  max_ttl_seconds: number; ready: boolean; blockers: string[]; execution: string;
};

const LIVE = { refetchInterval: 5000 };

function q<T>(key: unknown[], path: string | null, opts: Partial<UseQueryOptions<T>> = {}) {
  return useQuery<T>({
    queryKey: key,
    queryFn: ({ signal }) => get<T>(path as string, signal),
    enabled: path !== null,
    ...opts,
  });
}

export const useMe = () => q<Me>(["me"], "/api/v1/session/me", { retry: false });
export const useOverview = () => q<Overview>(["overview"], "/api/v1/overview", LIVE);
export const useIncidents = (params: Record<string, string>) => {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
  return q<Page<Incident>>(["incidents", qs], `/api/v1/incidents${qs ? `?${qs}` : ""}`, LIVE);
};
export const useIncident = (id: string) => q<IncidentDetail>(["incident", id], id ? `/api/v1/incidents/${id}` : null, LIVE);
export const useTimeline = (id: string) => q<TimelineItem[]>(["timeline", id], `/api/v1/incidents/${id}/timeline`, LIVE);
export const useEvidence = (id: string) => q<Evidence>(["evidence", id], `/api/v1/incidents/${id}/evidence`, LIVE);
export const useDiagnoses = (id: string) => q<Diagnosis[]>(["diagnoses", id], id ? `/api/v1/incidents/${id}/diagnoses` : null, LIVE);
export const useDiagnosis = (id: string) => q<Diagnosis>(["diagnosis", id], `/api/v1/diagnoses/${id}`);
export const useIncidentReproductions = (id: string) =>
  q<Reproduction[]>(["incident-repros", id], id ? `/api/v1/incidents/${id}/reproductions` : null, LIVE);
export const useIncidentPatches = (id: string) => q<Patch[]>(["incident-patches", id], id ? `/api/v1/incidents/${id}/patches` : null, LIVE);
export const useReproductions = () => q<Reproduction[]>(["reproductions"], "/api/v1/reproductions", LIVE);
export const usePatches = () => q<Patch[]>(["patches"], "/api/v1/patches", LIVE);
export const usePatch = (id: string) => q<Patch>(["patch", id], `/api/v1/patches/${id}`, LIVE);
export const usePatchVerifications = (id: string) =>
  q<Verification[]>(["patch-verifications", id], id ? `/api/v1/patches/${id}/verifications` : null, LIVE);
export const usePatchLabApplies = (id: string) =>
  q<Schemas["LabApplyOut"][]>(["patch-lab-applies", id], id ? `/api/v1/patches/${id}/lab-applies` : null, LIVE);
export const usePatchApprovals = (id: string) => q<Approval[]>(["patch-approvals", id], id ? `/api/v1/patches/${id}/approvals` : null, LIVE);
export const useVerifications = () => q<Verification[]>(["verifications"], "/api/v1/verifications", LIVE);
export const useVerification = (id: string) => q<Verification>(["verification", id], `/api/v1/verifications/${id}`, LIVE);
export const useTasks = (status: string) =>
  q<Page<Task>>(["tasks", status], `/api/v1/tasks${status ? `?status=${status}` : ""}`, LIVE);
export const useTrace = (taskId: string) => q<Trace>(["trace", taskId], `/api/v1/tasks/${taskId}/trace`);
export const useSources = () => q<Source[]>(["sources"], "/api/v1/sources", LIVE);
export const useIntegrations = () => q<Integration[]>(["integrations"], "/api/v1/integrations", LIVE);
export const useTargets = () => q<Page<Target>>(["targets"], "/api/v1/targets");
export const useUnresolvedIdentities = () =>
  q<UnresolvedIdentities>(["identities"], "/api/v1/identities/unresolved", LIVE);
export const useSecurityEvents = (decision: string) =>
  q<Page<SecurityEvent>>(["security", decision], `/api/v1/security/events${decision ? `?decision=${decision}` : ""}`, LIVE);
export const useAudit = () => q<Page<AuditRow>>(["audit"], "/api/v1/audit?limit=100");
export const useAuditIntegrity = () => q<Schemas["AuditIntegrityOut"]>(["audit-integrity"], "/api/v1/audit/integrity");
export const useJobs = (kind: string) => q<Page<Job>>(["jobs", kind], `/api/v1/jobs${kind ? `?kind=${kind}` : ""}`, LIVE);
export const useJob = (id: string | null) => q<Job>(["job", id], id ? `/api/v1/jobs/${id}` : null, { refetchInterval: 2000 });
export const useRunners = () => q<Runner[]>(["runners"], "/api/v1/runners", LIVE);
export const useScenarios = () => q<Scenario[]>(["scenarios"], "/api/v1/lab/scenarios", LIVE);
export const useExperiments = () => q<Experiment[]>(["experiments"], "/api/v1/lab/experiments", LIVE);
export const useSettings = () => q<Record<string, unknown>>(["settings"], "/api/v1/settings");

/** Incident workflow reconciliation plan (spec incident-workflow-reconciliation); operator role. */
export interface ReconcileIncident {
  incident_id: string; row_version: number; workflow_status: string; category: string | null;
  klass: "RB" | "RH" | "skip"; action: "resolved" | "cancelled" | null; reason: string; attribution: string | null;
}
export interface ReconcilePatch {
  patch_id: string; incident_id: string; version: number; row_version: number; action: string;
  approvals: { id: string; status: string }[];
}
export interface ReconcilePlan {
  generated_at: string; plan_digest: string; incidents: ReconcileIncident[]; patches: ReconcilePatch[];
  counts: { resolved: number; cancelled: number; skipped: number; patches_to_proposed: number };
}
export const useReconcilePlan = (enabled: boolean) =>
  q<ReconcilePlan>(["reconcile-plan"], enabled ? "/api/v1/reconciliation/incidents" : null);

/** A write action with a fresh Idempotency-Key per user intent and cache refresh afterwards. */
export function useAction<TBody, TResult>(path: string | ((body: TBody) => string), invalidate: unknown[][] = []) {
  const client = useQueryClient();
  return useMutation<TResult, Error, TBody>({
    mutationFn: (body: TBody) => {
      const url = typeof path === "function" ? path(body) : path;
      return post<TResult>(url, body, newIdempotencyKey());
    },
    onSuccess: () => {
      for (const key of invalidate) void client.invalidateQueries({ queryKey: key });
    },
  });
}
