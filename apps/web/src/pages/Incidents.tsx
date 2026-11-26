import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  useAction, useDiagnoses, useDiagnosis, useEvidence, useIncident, useIncidentPatches, useIncidentReproductions,
  useIncidents, useIntegrations, useTimeline, type Accepted, type Diagnosis,
} from "../api/hooks";
import { JobStatus } from "../components/JobStatus";
import { PageTitle, hasRole, useRoles } from "../components/Layout";
import { RecoveryCard, type Recovery, type TransitionRow } from "../components/RecoveryCard";
import { SecurityReviewCard } from "../components/SecurityReviewCard";
import { Timeline } from "../components/Timeline";
import { BaselineNotice } from "./Repair";
import {
  AutoKV, Badge, Card, ConfirmButton, EmptyState, JsonBlock, KeyValue, Mono, QueryState, Segmented, Select, SeverityBadge,
  SourceTag, StatusBadge, Table,
} from "../components/ui";
import { useI18n, type Key } from "../i18n";
import { shortId, timestamp } from "../lib/format";

const MAIN_FLOW = ["detected", "investigating", "reproduced", "patch_proposed", "verifying", "verified", "awaiting_approval", "resolved"];
const WORKFLOW = [...MAIN_FLOW, "insufficient_evidence", "blocked", "failed", "cancelled", "contained"];

export function IncidentsPage() {
  const { t, ago, status, incidentTitle } = useI18n();
  const [params] = useSearchParams();
  const [filters, setFilters] = useState({
    state: params.get("state") ?? (params.get("workflow_status") ? "" : "open"),
    severity: params.get("severity") ?? "",
    workflow_status: params.get("workflow_status") ?? "",
    q: params.get("q") ?? "",
    kind: params.get("kind") ?? "",
  });
  const incidents = useIncidents(filters);
  return (
    <>
      <PageTitle kicker={t("incidents.kicker")} title={t("incidents.title")} subtitle={t("incidents.subtitle")} />
      <form className="flex flex-wrap items-end gap-4 border-t-[3px] border-line pt-4" onSubmit={(e) => e.preventDefault()} aria-label={t("incidents.filters")}>
        <Segmented label={t("incidents.colState")} value={filters.state} onChange={(v) => setFilters({ ...filters, state: v })}
          options={[{ value: "open", label: status("open") }, { value: "resolved", label: status("resolved") }, { value: "", label: t("common.all") }]} />
        <Segmented label={t("incidents.kind")} value={filters.kind} onChange={(v) => setFilters({ ...filters, kind: v })}
          options={[{ value: "business", label: t("incidents.kindBusiness") }, { value: "security", label: t("incidents.kindSecurity") }, { value: "", label: t("common.all") }]} />
        <Select label={t("incidents.severity")} value={filters.severity} onChange={(v) => setFilters({ ...filters, severity: v })}
          options={[{ value: "", label: t("common.any") }, ...["P1", "P2", "P3"].map((s) => ({ value: s, label: s }))]} />
        <Select label={t("incidents.workflow")} value={filters.workflow_status} onChange={(v) => setFilters({ ...filters, workflow_status: v })}
          options={[{ value: "", label: t("common.all") }, ...WORKFLOW.map((w) => ({ value: w, label: status(w) }))]} />
        <label className="flex min-w-[220px] flex-1 flex-col gap-1">
          <span className="font-mono text-xs uppercase">{t("common.search")}</span>
          <input type="search" value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value })} placeholder={t("incidents.searchPlaceholder")} className="field-input" />
        </label>
      </form>
      <QueryState query={incidents} empty={(p) => p.items.length ? null : <EmptyState title={t("incidents.empty")} />}>{(p) => (
        <>
        {/* Phone: one card per incident, as in the design; wider screens get the table. */}
        <ul className="flex flex-col md:hidden">
          {p.items.map((i) => (
            <li key={i.id} className="border-b border-line py-3.5">
              <div className="flex items-center justify-between gap-2"><span className="font-mono text-xs">{i.severity} · {shortId(i.id)}</span><StatusBadge status={i.workflow_status} /></div>
              <Link to={`/incidents/${i.id}`} className="mt-1 block break-words text-xl font-black leading-snug no-underline">{i.title ? incidentTitle(i.title) : shortId(i.id)}</Link>
              <div className="mt-0.5 break-all font-mono text-xs">{i.category ?? "—"} · {ago(i.last_seen)}</div>
            </li>
          ))}
        </ul>
        <div className="hidden md:block">
        <Table minWidth={900} head={[t("incidents.colSeverity"), t("incidents.colIncident"), t("incidents.colWorkflow"), t("incidents.colAlerts"), t("incidents.colLast"), t("incidents.colReliability")]}
          rows={p.items.map((i) => [
            <SeverityBadge key="s" severity={i.severity} />,
            <div key="t" className="min-w-0">
              <Link className="block break-words font-cond text-[22px] font-extrabold leading-tight no-underline hover:underline" to={`/incidents/${i.id}`} title={i.title ?? undefined}>{i.title ? incidentTitle(i.title) : shortId(i.id)}</Link>
              <div className="mt-0.5 font-mono text-xs">{i.category ?? "—"}{i.trace_id ? ` · trace ${shortId(i.trace_id, 12)}` : ""}</div>
            </div>,
            <StatusBadge key="w" status={i.workflow_status} />,
            <span key="a" className="font-mono text-xs">{i.alert_count}</span>,
            <span key="l" className="font-mono text-xs" title={timestamp(i.last_seen)}>{ago(i.last_seen)}</span>,
            <StatusBadge key="r" status={String(i.data_reliability?.worst_state ?? "unsupported")} />,
          ])} />
        </div>
        </>
      )}</QueryState>
    </>
  );
}

/** The incident workflow as a row of segments: ink = done, signal = current, grey = ahead. */
function FlowBar({ current }: { current: string }) {
  const { t, status } = useI18n();
  const index = MAIN_FLOW.indexOf(current);
  return (
    <div>
      <ol aria-label={t("incidents.workflowSteps")} className="grid grid-cols-2 border-b border-line sm:grid-cols-4 lg:grid-cols-8">
        {MAIN_FLOW.map((step, i) => {
          const state = index < 0 ? "ahead" : i < index ? "done" : i === index ? "now" : "ahead";
          return (
            <li key={step} aria-current={state === "now" ? "step" : undefined}
              className={`border-t-[6px] py-2 pr-2 font-mono text-[11.5px] uppercase ${state === "done" ? "border-fg" : state === "now" ? "border-accent font-semibold" : "border-hair text-muted"}`}>
              {state === "now" ? "● " : ""}{status(step)}
            </li>
          );
        })}
      </ol>
      {index < 0 && <div className="mt-2"><StatusBadge status={current} /></div>}
    </div>
  );
}

function HypothesisView({ d }: { d: Diagnosis }) {
  const { t, rule, status } = useI18n();
  if (!d.hypotheses.length) {
    return <EmptyState title={t("diagnosis.noRootCause")}>{t("diagnosis.noRootCauseBody", { missing: d.missing_evidence.slice(0, 5).join("; ") || "—" })}</EmptyState>;
  }
  return (
    <div className="flex flex-col gap-4">
      {d.hypotheses.map((h) => {
        const loc = (h.code_location ?? {}) as Record<string, unknown>;
        const validation = h.validation as { accepted: boolean; reasons: string[] } | undefined;
        const isLlm = h.source === "llm";
        return (
          <div key={String(h.id)} className={`flex flex-col gap-2 ${isLlm ? "border-2 border-dotted border-fg p-3" : ""}`}>
            <div className="flex flex-wrap items-baseline justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={isLlm ? "sim" : "progress"} icon="">{isLlm ? t("diagnosis.llmHypothesis") : t("diagnosis.rule", { id: String(h.rule_id) })}</Badge>
                  {validation && <Badge tone={validation.accepted ? "done" : "hot"}>{validation.accepted ? t("diagnosis.validated") : t("diagnosis.rejected")}</Badge>}
                </div>
                {!isLlm && h.rule_id ? <div className="mt-1 font-cond text-[28px] font-extrabold leading-tight">{String(h.rule_id)} — {rule(String(h.rule_id), null)}</div> : null}
                <p className="mt-1">{String(h.summary)}</p>
              </div>
              <div className="ml-auto text-right">
                <div className="font-mono text-xs uppercase">{t("diagnosis.support")}</div>
                <div className="font-wide text-3xl font-black uppercase leading-none">{status(String(h.support_level))}</div>
              </div>
            </div>
            {loc.file || loc.runtime_path ? (
              <div className="flex flex-wrap items-center gap-2 bg-fg px-3 py-2 font-mono text-xs text-bg">
                <span className="uppercase opacity-70">{t("diagnosis.codeLocation")}</span>
                <span className="break-all">{String(loc.file ?? loc.runtime_path)}:{String(loc.line ?? "?")}</span>
                <span className="opacity-70">{t("diagnosis.in")}</span><span>{String(loc.function ?? "?")}</span>
                {loc.authorized === false ? <Badge tone="hot">{t("diagnosis.outsidePaths")}</Badge> : loc.authorized ? <span className="ml-auto bg-bg px-1.5 text-fg">✓ {t("diagnosis.authorizedPath")}</span> : null}
              </div>
            ) : null}
            <p className="font-mono text-xs text-muted">{t("diagnosis.supportingIds", {
              ids: (h.supporting_evidence_ids as string[]).map((id) => shortId(id)).join(", ") || "—",
              n: (h.contradicting_evidence_ids as string[]).length,
            })}</p>
            {(h.missing_evidence as string[]).length > 0 && <p className="text-xs">{t("diagnosis.missing", { items: (h.missing_evidence as string[]).join("; ") })}</p>}
            {validation && !validation.accepted && <p className="text-xs text-bad">{t("diagnosis.rejectedBecause", { reasons: validation.reasons.join("; ") })}</p>}
          </div>
        );
      })}
    </div>
  );
}

const AGREEMENT_HINT: Record<string, Key> = {
  agrees_with_rules: "diagnosis.agreementAgrees", different_location: "diagnosis.agreementDifferent",
  rules_insufficient: "diagnosis.agreementRulesInsufficient",
};

/** Rule evidence strength and LLM agreement are separate facts; "partial" says nothing about the model. */
function EvidenceVsAgreement({ d }: { d: Diagnosis }) {
  const { t, status } = useI18n();
  const top = d.hypotheses.find((h) => h.source !== "llm");
  const llm = (d.llm ?? {}) as Record<string, unknown>;
  const agreement = typeof llm.agreement === "string" ? llm.agreement : null;
  const llmState = agreement ?? (typeof llm.status === "string" ? llm.status : "not_requested");
  const missing = ((top?.missing_evidence as string[] | undefined) ?? []);
  return (
    <div data-testid="evidence-vs-agreement" className="grid gap-3 border-2 border-line p-3 text-sm sm:grid-cols-2">
      <div className="min-w-0">
        <div className="font-mono text-xs uppercase">{t("diagnosis.ruleEvidence")}</div>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <StatusBadge status={d.assessment} />
          {top ? <span className="font-mono text-xs">{t("diagnosis.topRuleSupport", { rule: String(top.rule_id ?? "?"), level: status(String(top.support_level)) })}</span> : null}
        </div>
        <p className="mt-1 text-xs text-muted">{t("diagnosis.ruleEvidenceHint")}</p>
        {missing.length > 0 && <p className="mt-1 text-xs">{t("diagnosis.missing", { items: missing.join("; ") })}</p>}
      </div>
      <div className="min-w-0">
        <div className="font-mono text-xs uppercase">{t("diagnosis.llmAgreement")}</div>
        <div className="mt-1"><Mono>{llmState}</Mono></div>
        <p className="mt-1 text-xs text-muted">{t((agreement && AGREEMENT_HINT[agreement]) || "diagnosis.noAgreement")}</p>
      </div>
    </div>
  );
}

export function DiagnosisSummary({ d }: { d: Diagnosis }) {
  const { t, rule, status } = useI18n();
  const others = d.candidates.slice(1);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={d.assessment} />
        <Badge icon="">{t("incidents.revision", { n: d.revision })}</Badge>
        <Badge tone="progress" icon="">{status(d.generated_by)}</Badge>
        {d.category && <Badge icon="">{d.category}</Badge>}
        <Badge tone={d.time_confidence === "trusted" ? "done" : "hot"}>{t("diagnosis.time", { value: status(d.time_confidence) })}</Badge>
        <Link className="ml-auto text-sm font-semibold" to={`/diagnoses/${d.id}`}>{t("diagnosis.full")} →</Link>
      </div>
      <EvidenceVsAgreement d={d} />
      <HypothesisView d={d} />
      <div className="border-t border-line pt-3">
        <h3 className="font-wide text-[13px] font-extrabold uppercase">{t("diagnosis.whyNot")}</h3>
        {others.length === 0 ? <p className="mt-1 text-xs text-muted">{t("diagnosis.noOthers")}</p> : (
          <ul className="mt-1 flex flex-col">
            {others.map((c) => (
              <li key={String(c.rule_id)} className="flex flex-wrap items-baseline gap-2 border-b border-hair py-1.5 text-xs">
                <Mono>{String(c.rule_id)}</Mono> <span className="font-semibold">{rule(String(c.rule_id), String(c.title ?? ""))}</span>
                <StatusBadge status={String(c.support_level)} /> <span className="text-muted">{((c.missing as string[]) ?? []).slice(0, 2).join("; ")}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-1 font-mono text-xs text-muted">{t("diagnosis.notApplicable", { n: d.missing_evidence.filter((m) => m.startsWith("[R")).length })}</p>
      </div>
    </div>
  );
}

type Tab = "timeline" | "evidence" | "diagnosis" | "reproductions" | "patches";
const TABS: { id: Tab; key: Key }[] = [
  { id: "timeline", key: "incidents.tabTimeline" }, { id: "evidence", key: "incidents.tabEvidence" },
  { id: "diagnosis", key: "incidents.tabDiagnosis" }, { id: "reproductions", key: "incidents.tabReproductions" },
  { id: "patches", key: "incidents.tabPatches" },
];

export function IncidentDetailPage() {
  const { t, ago, status, incidentTitle } = useI18n();
  const { id = "" } = useParams();
  const incident = useIncident(id);
  const roles = useRoles();
  const [search] = useSearchParams();
  const requested = search.get("tab");
  const [tab, setTab] = useState<Tab>(TABS.some((x) => x.id === requested) ? (requested as Tab) : "diagnosis");
  const integrations = useIntegrations();
  const llmStatus = integrations.data?.find((x) => x.name === "llm")?.status;
  const llmAvailable = llmStatus === "connected" || llmStatus === "degraded";
  const [llmChoice, setUseLlm] = useState(true);
  const useLlm = llmAvailable && llmChoice;
  const [job, setJob] = useState<string | null>(null);
  const diagnose = useAction<{ use_llm: boolean }, Accepted>(`/api/v1/incidents/${id}/diagnoses`, [["diagnoses", id], ["incident", id]]);
  const reproduce = useAction<{ runs: number }, Accepted>(`/api/v1/incidents/${id}/reproductions`, [["incident-repros", id]]);
  const transition = useAction<{ to_status: string; reason: string; expected_version: number }, unknown>(`/api/v1/incidents/${id}/transitions`, [["incident", id]]);
  return (
    <QueryState query={incident}>{(i) => {
      const reliability = (i.data_reliability ?? {}) as Record<string, unknown>;
      const alerts = i.alerts ?? [];
      return (
        <>
          <PageTitle
            kicker={<><Link to="/incidents">{t("incidents.title")}</Link> / {i.severity} · {i.category ?? "—"}</>}
            title={i.title ? incidentTitle(i.title) : t("incidents.title")}
            subtitle={<span className="font-mono text-xs">{shortId(i.id)} · {t("incidents.firstSeen", { at: timestamp(i.first_seen) })} · {t("incidents.lastSeen", { ago: ago(i.last_seen) })}{i.trace_id ? ` · trace ${shortId(i.trace_id, 12)}` : ""}</span>}
            actions={hasRole(roles, "operator") ? <>
              <label className="flex items-center gap-2 font-mono text-xs uppercase" title={llmAvailable ? t("incidents.llmOnHint") : t("incidents.llmOffHint")}>
                <input type="checkbox" className="h-4 w-4" checked={useLlm} disabled={!llmAvailable} onChange={(e) => setUseLlm(e.target.checked)} />
                {llmAvailable ? t("incidents.llmOn") : t("incidents.llmOff")}
              </label>
              <ConfirmButton label={t("incidents.runDiagnosis")} onConfirm={async () => setJob((await diagnose.mutateAsync({ use_llm: useLlm })).job_id)} />
              <ConfirmButton label={t("incidents.reproduce")} variant="danger" description={t("incidents.reproduceHint")}
                onConfirm={async () => setJob((await reproduce.mutateAsync({ runs: 3 })).job_id)} />
              {!["cancelled", "resolved", "contained"].includes(i.workflow_status) && (
                <ConfirmButton label={t("incidents.cancelIncident")} variant="danger" onConfirm={() => transition.mutateAsync(
                  { to_status: "cancelled", reason: t("incidents.cancelReason"), expected_version: i.row_version })} />
              )}
            </> : null} />
          {job && <JobStatus jobId={job} />}
          {i.workflow_status === "awaiting_approval" && <AwaitingBaseline id={i.id} />}
          {i.category === "security.blocked_tool" && <SecurityReviewCard incident={i} />}
          <FlowBar current={i.workflow_status} />
          {i.state === "resolved" && <RecoveryCard recovery={(i.recovery ?? {}) as Recovery} transitions={(i.transitions ?? []) as unknown as TransitionRow[]} />}

          <div className="grid gap-7 lg:grid-cols-12">
            <div className="grid grid-cols-2 border-y border-line sm:grid-cols-4 lg:col-span-8">
              {([
                [t("incidents.severityLabel"), <SeverityBadge key="s" severity={i.severity} />],
                [t("incidents.workflowLabel"), <StatusBadge key="w" status={i.workflow_status} />],
                [t("incidents.alerts"), <span key="a" className="text-sm">{t("incidents.alertsValue", { n: alerts.length, c: alerts.filter((a) => a.correlated).length })}</span>],
                [t("incidents.symptom"), <span key="r" className="break-all font-mono text-xs">{String(i.symptom_resource?.source_id ?? "—")}</span>],
              ] as [string, JSX.Element][]).map(([label, value], n) => (
                <div key={label} className={`min-w-0 p-3 ${n % 4 !== 3 ? "sm:border-r sm:border-line" : ""}`}>
                  <div className="mb-1 font-mono text-xs uppercase">{label}</div>{value}
                </div>
              ))}
            </div>
            <Card variant="ink" className="lg:col-span-4">
              <div className="font-mono text-xs uppercase opacity-70">{t("incidents.reliability")}</div>
              <div className="font-wide text-3xl font-black uppercase leading-tight">{status(String(reliability.worst_state ?? "unsupported"))}</div>
              <div className="mt-2 space-y-0.5 font-mono text-xs opacity-90">
                <div>{t("incidents.trace")}: {i.trace_id ? shortId(i.trace_id, 16) : "—"}</div>
                <div>{t("incidents.task")}: {i.task_id ? <Link to={`/traces/${i.task_id}`}>{shortId(i.task_id, 16)}</Link> : "—"}</div>
                <div>{t("incidents.ltState")}: {status(i.state)}</div>
              </div>
            </Card>
          </div>

          <div role="tablist" aria-label={t("incidents.sections")} className="flex flex-wrap gap-x-5 border-b border-line">
            {TABS.map((tb) => (
              <button key={tb.id} type="button" role="tab" aria-selected={tab === tb.id} onClick={() => setTab(tb.id)}
                className={`-mb-px border-b-[3px] py-2 text-[13px] font-bold uppercase tracking-[0.04em] ${tab === tb.id ? "border-accent" : "border-transparent hover:border-fg"}`}>{t(tb.key)}</button>
            ))}
          </div>
          {tab === "timeline" && <TimelineTab id={id} />}
          {tab === "evidence" && <EvidenceTab id={id} />}
          {tab === "diagnosis" && <DiagnosisTab id={id} />}
          {tab === "reproductions" && <ReproductionsTab id={id} />}
          {tab === "patches" && <PatchesTab id={id} />}
          <details className="font-mono text-xs"><summary className="cursor-pointer uppercase">{t("incidents.reliability")} · JSON</summary><JsonBlock value={i.data_reliability} /></details>
        </>
      );
    }}</QueryState>
  );
}

function TimelineTab({ id }: { id: string }) {
  const { t } = useI18n();
  const timeline = useTimeline(id);
  return <QueryState query={timeline} empty={(tl) => tl.length ? null : <EmptyState title={t("incidents.noEvents")} />}>{(tl) => <Timeline items={tl} />}</QueryState>;
}

function EvidenceTab({ id }: { id: string }) {
  const { t } = useI18n();
  const evidence = useEvidence(id);
  return (
    <QueryState query={evidence}>{(e) => (
      <div className="grid gap-7 lg:grid-cols-12">
        <Card index="01" className="lg:col-span-8" title={e.diagnosis_revision ? t("incidents.supportingRev", { n: e.diagnosis_revision }) : t("incidents.supporting")}>
          {e.supporting.length === 0 ? <EmptyState title={t("incidents.noCited")} /> : (
            <ul className="flex flex-col">{e.supporting.map((ev) => (
              <li key={ev.id} className="grid gap-x-4 gap-y-1 border-b border-hair py-3 sm:grid-cols-[150px_minmax(0,1fr)]">
                <div className="flex flex-wrap gap-1"><SourceTag sourceType={ev.source_type} />{ev.source_expired && <Badge tone="off">{t("incidents.sourceExpired")}</Badge>}</div>
                <div className="min-w-0">
                  <div className="font-semibold">{ev.claim ?? ev.source_ref}</div>
                  <div className="font-mono text-xs text-muted">{shortId(ev.id)} · {ev.kind}{ev.location && ev.location.file ? ` · ${t("incidents.at")} ${String(ev.location.file)}:${String(ev.location.line)}` : ""}</div>
                </div>
              </li>))}</ul>
          )}
        </Card>
        <div className="flex flex-col gap-7 lg:col-span-4">
          <Card index="02" title={t("incidents.contradicting")}>
            {e.contradicting.length === 0 ? <p className="text-sm text-muted">{t("incidents.noneFound")}</p> : (
              <ul className="space-y-1 text-sm">{e.contradicting.map((ev) => <li key={ev.id}><Mono>{shortId(ev.id)}</Mono> {ev.claim ?? ev.kind}</li>)}</ul>
            )}
          </Card>
          <Card index="03" title={t("incidents.missing")}>
            {e.missing.length === 0 ? <p className="text-sm text-muted">{t("incidents.nothingMissing")}</p> : (
              <ul className="list-disc space-y-1 pl-5 text-sm">{e.missing.map((m) => <li key={m}>{m}</li>)}</ul>
            )}
          </Card>
          <Card index="04" title={t("incidents.relatedEvents")}>
            <ul className="space-y-1 font-mono text-xs">{e.related_events.map((r, k) => (
              <li key={k} className="break-all">{String(r.type)} {String(r.service ?? "")} {timestamp(String(r.occurred_at))}</li>
            ))}</ul>
          </Card>
        </div>
      </div>
    )}</QueryState>
  );
}

function DiagnosisTab({ id }: { id: string }) {
  const { t, status } = useI18n();
  const diagnoses = useDiagnoses(id);
  return (
    <QueryState query={diagnoses} empty={(d) => d.length ? null : <EmptyState title={t("incidents.noDiagnosis")}>{t("incidents.noDiagnosisBody")}</EmptyState>}>{(list) => (
      <div className="flex flex-col gap-7">
        <Card index="01" title={t("incidents.latest")}><DiagnosisSummary d={list[0]} /></Card>
        {list.length > 1 && (
          <Card index="02" title={t("incidents.history")}>
            <Table head={[t("incidents.colRevision"), t("incidents.colAssessment"), t("incidents.colGeneratedBy"), t("incidents.colCreated")]} rows={list.map((d) => [
              <Link key="r" className="font-semibold" to={`/diagnoses/${d.id}`}>{t("incidents.revision", { n: d.revision })}</Link>,
              <StatusBadge key="a" status={d.assessment} />, status(d.generated_by), <span key="c" className="font-mono text-xs">{timestamp(String(d.created_at))}</span>,
            ])} />
          </Card>
        )}
      </div>
    )}</QueryState>
  );
}

function ReproductionsTab({ id }: { id: string }) {
  const { t } = useI18n();
  const repros = useIncidentReproductions(id);
  return (
    <QueryState query={repros} empty={(r) => r.length ? null : <EmptyState title={t("incidents.notReproduced")} />}>{(list) => (
      <Table head={[t("incidents.colReproduction"), t("incidents.colResult"), t("incidents.colExecution"), t("incidents.colRuns"), t("incidents.colCommit"), t("incidents.colCreated")]} rows={list.map((r) => [
        <Mono key="i">{shortId(r.id)}</Mono>, <StatusBadge key="r" status={r.result} />,
        <SourceTag key="e" sourceType={r.mode} executionMode={r.execution_mode} />, r.runs.length,
        <Mono key="c">{shortId(r.source_commit, 10)}</Mono>, <span key="t" className="font-mono text-xs">{timestamp(String(r.created_at))}</span>,
      ])} />
    )}</QueryState>
  );
}

/** Spec console-approval-clarity R11: the patch awaiting approval can no longer be approved once the lab moved on. */
function AwaitingBaseline({ id }: { id: string }) {
  const patches = useIncidentPatches(id);
  const pending = (patches.data ?? []).find((p) => ["proposed", "approved_for_lab"].includes(p.status));
  return pending ? <BaselineNotice p={pending} link /> : null;
}

function PatchesTab({ id }: { id: string }) {
  const { t, status } = useI18n();
  const patches = useIncidentPatches(id);
  return (
    <QueryState query={patches} empty={(p) => p.length ? null : <EmptyState title={t("incidents.noPatches")} />}>{(list) => (
      <Table head={[t("incidents.colPatch"), t("incidents.colStatus"), t("incidents.colRisk"), t("incidents.colFiles"), t("incidents.colGeneratedBy"), t("incidents.colCreated")]} rows={list.map((p) => [
        <Link key="p" className="font-semibold" to={`/patches/${p.id}`}>v{p.version} · {shortId(p.id)}</Link>,
        <StatusBadge key="s" status={p.status} />, <StatusBadge key="r" status={p.risk_level === "none" ? "passed" : p.risk_level} label={p.risk_level} />,
        <span key="f" className="break-all font-mono text-xs">{p.files.join(", ")}</span>, status(String(p.model_provenance.generated_by ?? "")),
        <span key="c" className="font-mono text-xs">{timestamp(String(p.created_at))}</span>,
      ])} />
    )}</QueryState>
  );
}

export function DiagnosisPage() {
  const { t, rule, status, integrationNote } = useI18n();
  const { id = "" } = useParams();
  const diagnosis = useDiagnosis(id);
  return (
    <QueryState query={diagnosis}>{(d) => {
      const candidates = d.candidates as Record<string, unknown>[];
      const top = candidates[0];
      const llm = (d.llm ?? {}) as Record<string, unknown>;
      const { status: llmStatus, ...llmRest } = llm;
      const windowStart = String(d.window_start);
      const windowEnd = String(d.window_end);
      return (
        <>
          <PageTitle kicker={<Link to={`/incidents/${d.incident_id}`}>← {t("diagnosis.backToIncident")}</Link>} title={t("diagnosis.title", { n: d.revision })}
            subtitle={<div className="mt-1 flex flex-wrap gap-2"><StatusBadge status={d.assessment} /><Badge tone="progress" icon="">{status(d.generated_by)}</Badge>
              <Badge tone={d.time_confidence === "trusted" ? "done" : "hot"}>{t("diagnosis.time", { value: status(d.time_confidence) })}</Badge>
              <Badge tone={d.context_truncated ? "hot" : "off"}>{d.context_truncated ? t("diagnosis.contextTruncated") : t("diagnosis.contextComplete")}</Badge></div>}
            actions={top ? <div className="text-right"><div className="font-mono text-xs uppercase">{t("diagnosis.topCandidate")}</div>
              <div className="font-wide text-4xl font-black leading-none">{String(top.rule_id)}</div>
              <div className="font-mono text-xs">{status(String(top.support_level))}</div></div> : null} />

          <Card index="01" title={t("diagnosis.candidates")} actions={<span className="font-mono text-xs uppercase">{t("diagnosis.candidatesHint")}</span>}>
            <Table minWidth={860} head={[t("diagnosis.colRank"), t("diagnosis.colRule"), t("diagnosis.colTitle"), t("diagnosis.support"), t("diagnosis.colEvidence"), t("diagnosis.colMissing"), t("diagnosis.colVersion")]}
              rows={candidates.map((c, i) => [
                <span key="r" className="font-mono text-xs">{i + 1}</span>,
                <Mono key="id">{String(c.rule_id)}</Mono>,
                <span key="t" className="font-cond text-lg font-extrabold">{rule(String(c.rule_id), String(c.title ?? ""))}</span>,
                <StatusBadge key="s" status={String(c.support_level)} />,
                <span key="e" className="font-mono text-xs">{((c.supporting as unknown[]) ?? []).length}{((c.contradicting as unknown[]) ?? []).length ? ` / −${((c.contradicting as unknown[]) ?? []).length}` : ""}</span>,
                <span key="m" className="text-xs text-muted">{((c.missing as string[]) ?? []).slice(0, 2).join("; ") || "—"}</span>,
                <span key="v" className="font-mono text-xs">{d.rule_versions[String(c.rule_id)] ? String(d.rule_versions[String(c.rule_id)]) : "—"}</span>,
              ])} />
          </Card>

          <div className="grid gap-7 lg:grid-cols-12">
            <Card index="02" title={t("diagnosis.impact")} className="lg:col-span-7">
              <div className="grid border-b border-line sm:grid-cols-2">
                <div className="min-w-0 py-2 sm:border-r sm:border-line sm:pr-4">
                  <div className="mb-2 font-mono text-xs uppercase">{t("diagnosis.observed")}</div>
                  <AutoKV value={d.observed_impact as Record<string, unknown>} translate={integrationNote} />
                </div>
                <div className="min-w-0 py-2 sm:pl-4">
                  <div className="mb-2 font-mono text-xs uppercase">{t("diagnosis.potential")} · <span className="normal-case text-muted">{t("diagnosis.potentialHint")}</span></div>
                  <AutoKV value={d.potential_impact as Record<string, unknown>} translate={integrationNote} />
                </div>
              </div>
            </Card>
            <section className="min-w-0 border-2 border-dashed border-fg p-4 lg:col-span-5">
              <div className="font-mono text-xs uppercase">03 · {t("diagnosis.modelStatus")}</div>
              <div className="my-1 font-wide text-3xl font-black uppercase leading-tight">{status(String(llmStatus ?? "not_configured"))}</div>
              <p className="text-sm">{t("diagnosis.modelNote")}</p>
              {Object.keys(llmRest).length > 0 && <div className="mt-3"><AutoKV value={llmRest} /></div>}
            </section>
          </div>

          <Card index="04" title={t("diagnosis.inputs")}>
            <div className="grid gap-7 lg:grid-cols-12">
              <div className="min-w-0 lg:col-span-7">
                <div className="mb-1.5 font-mono text-xs uppercase">{t("diagnosis.window")}</div>
                <div className="relative h-7 bg-fg" aria-hidden="true" />
                <div className="mt-1.5 flex justify-between font-mono text-xs"><span>{timestamp(windowStart)}</span><span>{timestamp(windowEnd)}</span></div>
              </div>
              <div className="min-w-0 lg:col-span-5">
                <KeyValue rows={[
                  [t("diagnosis.ruleVersions"), <span key="v" className="font-mono text-xs">{Object.entries(d.rule_versions).map(([k, v]) => `${k} ${String(v)}`).join(" · ")}</span>],
                  [t("incidents.colCreated"), <span key="c" className="font-mono text-xs">{timestamp(String(d.created_at))}</span>],
                ]} />
              </div>
            </div>
          </Card>

          <Card index="05" title={t("diagnosis.assessment")}><DiagnosisSummary d={d} /></Card>
          <details className="font-mono text-xs"><summary className="cursor-pointer uppercase">{t("diagnosis.raw")} · JSON</summary>
            <div className="mt-2 grid gap-4 lg:grid-cols-2"><JsonBlock value={d.candidates} /><JsonBlock value={{ llm: d.llm, observed: d.observed_impact, potential: d.potential_impact }} /></div>
          </details>
        </>
      );
    }}</QueryState>
  );
}
