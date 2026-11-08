import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  useAction, useDiagnoses, useDiagnosis, useEvidence, useIncident, useIncidentPatches, useIncidentReproductions,
  useIncidents, useIntegrations, useTimeline, type Accepted, type Diagnosis,
} from "../api/hooks";
import { JobStatus } from "../components/JobStatus";
import { PageTitle, hasRole, useRoles } from "../components/Layout";
import { Timeline } from "../components/Timeline";
import {
  Badge, Card, ConfirmButton, EmptyState, JsonBlock, KeyValue, Mono, QueryState, SourceTag, StatusBadge, Table,
} from "../components/ui";
import { ago, shortId, timestamp } from "../lib/format";

const WORKFLOW = ["", "detected", "investigating", "reproduced", "patch_proposed", "verifying", "verified",
  "awaiting_approval", "resolved", "insufficient_evidence", "blocked", "failed", "cancelled"];

export function IncidentsPage() {
  const [filters, setFilters] = useState({ severity: "", workflow_status: "", q: "" });
  const incidents = useIncidents(filters);
  return (
    <>
      <PageTitle title="Incidents" subtitle="Correlated by explicit trace/task id first, then service instance and verified dependencies." />
      <Card>
        <form className="mb-3 flex flex-wrap gap-2 text-sm" onSubmit={(e) => e.preventDefault()} aria-label="Incident filters">
          <label>Severity{" "}
            <select value={filters.severity} onChange={(e) => setFilters({ ...filters, severity: e.target.value })}
              className="rounded border border-line bg-panel px-1 py-0.5">
              <option value="">all</option><option>P1</option><option>P2</option><option>P3</option>
            </select>
          </label>
          <label>Workflow{" "}
            <select value={filters.workflow_status} onChange={(e) => setFilters({ ...filters, workflow_status: e.target.value })}
              className="rounded border border-line bg-panel px-1 py-0.5">
              {WORKFLOW.map((w) => <option key={w} value={w}>{w || "all"}</option>)}
            </select>
          </label>
          <label>Search{" "}
            <input value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value })} placeholder="title, trace id, task id"
              className="rounded border border-line bg-sunken px-2 py-0.5" />
          </label>
        </form>
        <QueryState query={incidents} empty={(p) => p.items.length ? null : <EmptyState title="No incidents match" />}>{(p) => (
          <Table head={["Incident", "Severity", "State", "Workflow", "Category", "Alerts", "Trace", "Last seen", "Data reliability"]}
            rows={p.items.map((i) => [
              <Link key="t" className="text-accent hover:underline" to={`/incidents/${i.id}`}>{i.title ?? shortId(i.id)}</Link>,
              <Badge key="s" tone={i.severity === "P1" ? "bad" : i.severity === "P2" ? "warn" : "muted"}>{i.severity}</Badge>,
              <StatusBadge key="st" status={i.state} />,
              <StatusBadge key="w" status={i.workflow_status} />,
              i.category ?? "—",
              i.alert_count,
              i.trace_id ? <Mono key="tr">{shortId(i.trace_id, 12)}</Mono> : "—",
              <span key="l" title={timestamp(i.last_seen)}>{ago(i.last_seen)}</span>,
              <StatusBadge key="r" status={String(i.data_reliability?.worst_state ?? "unsupported")} />,
            ])} />
        )}</QueryState>
      </Card>
    </>
  );
}

function HypothesisView({ d }: { d: Diagnosis }) {
  if (!d.hypotheses.length) {
    return <EmptyState title="No root cause asserted">The rules did not find enough evidence. Missing: {d.missing_evidence.slice(0, 5).join("; ") || "—"}</EmptyState>;
  }
  return (
    <div className="space-y-3">
      {d.hypotheses.map((h) => {
        const loc = (h.code_location ?? {}) as Record<string, unknown>;
        const validation = h.validation as { accepted: boolean; reasons: string[] } | undefined;
        return (
          <div key={String(h.id)} className="rounded-md border border-line p-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={h.source === "llm" ? "info" : "accent"}>{h.source === "llm" ? "LLM hypothesis" : `rule ${String(h.rule_id)}`}</Badge>
              <StatusBadge status={String(h.support_level)} />
              {validation && <Badge tone={validation.accepted ? "ok" : "bad"}>{validation.accepted ? "validated" : "rejected"}</Badge>}
            </div>
            <p className="mt-1 text-sm">{String(h.summary)}</p>
            {loc.file || loc.runtime_path ? (
              <p className="mt-1 text-xs">Code location: <Mono>{String(loc.file ?? loc.runtime_path)}:{String(loc.line ?? "?")}</Mono> in <Mono>{String(loc.function ?? "?")}</Mono>{" "}
                {loc.authorized === false ? <Badge tone="warn">outside allowed paths</Badge> : loc.authorized ? <Badge tone="ok">authorized path</Badge> : null}</p>
            ) : null}
            <p className="mt-1 text-xs text-muted">Supporting evidence: {(h.supporting_evidence_ids as string[]).map((id) => shortId(id)).join(", ") || "—"} · contradicting: {(h.contradicting_evidence_ids as string[]).length}</p>
            {(h.missing_evidence as string[]).length > 0 && <p className="text-xs text-warn">Missing: {(h.missing_evidence as string[]).join("; ")}</p>}
            {validation && !validation.accepted && <p className="text-xs text-bad">Rejected because: {validation.reasons.join("; ")}</p>}
          </div>
        );
      })}
    </div>
  );
}

export function DiagnosisSummary({ d }: { d: Diagnosis }) {
  const others = d.candidates.slice(1);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={d.assessment} />
        <Badge>{`revision ${d.revision}`}</Badge>
        <Badge tone="info">{d.generated_by.replace(/_/g, " ")}</Badge>
        {d.category && <Badge>{d.category}</Badge>}
        <Badge tone={d.time_confidence === "trusted" ? "ok" : "warn"}>{`time ${d.time_confidence}`}</Badge>
        <Link className="text-xs text-accent" to={`/diagnoses/${d.id}`}>full diagnosis →</Link>
      </div>
      <HypothesisView d={d} />
      <div>
        <h3 className="text-sm font-semibold">Why not the other candidates</h3>
        {others.length === 0 ? <p className="text-xs text-muted">No other rule matched the symptom.</p> : (
          <ul className="mt-1 space-y-1 text-xs">
            {others.map((c) => (
              <li key={String(c.rule_id)}><Mono>{String(c.rule_id)}</Mono> {String(c.title)} — <StatusBadge status={String(c.support_level)} /> {((c.missing as string[]) ?? []).slice(0, 2).join("; ")}</li>
            ))}
          </ul>
        )}
        <p className="mt-1 text-xs text-muted">Rules not applicable: {d.missing_evidence.filter((m) => m.startsWith("[R")).length}</p>
      </div>
    </div>
  );
}

export function IncidentDetailPage() {
  const { id = "" } = useParams();
  const incident = useIncident(id);
  const roles = useRoles();
  const [tab, setTab] = useState<"timeline" | "evidence" | "diagnosis" | "reproductions" | "patches">("timeline");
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
    <QueryState query={incident}>{(i) => (
      <>
        <PageTitle title={i.title ?? "Incident"} subtitle={<>
          <Mono>{i.id}</Mono> · first seen {timestamp(i.first_seen)} · last seen {ago(i.last_seen)}
        </>} actions={hasRole(roles, "operator") ? <>
          <label className="flex items-center gap-1 text-xs" title={llmAvailable ? "Adds a validated LLM hypothesis to the rule diagnosis"
            : "No model is configured; diagnosis uses the deterministic rules only"}>
            <input type="checkbox" checked={useLlm} disabled={!llmAvailable} onChange={(e) => setUseLlm(e.target.checked)} />
            {llmAvailable ? "LLM-assisted" : "LLM not configured"}
          </label>
          <ConfirmButton label="Run diagnosis" onConfirm={async () => setJob((await diagnose.mutateAsync({ use_llm: useLlm })).job_id)} />
          <ConfirmButton label="Reproduce in lab" description="runs 3× in an isolated sandbox"
            onConfirm={async () => setJob((await reproduce.mutateAsync({ runs: 3 })).job_id)} />
          {!["cancelled", "resolved"].includes(i.workflow_status) && (
            <ConfirmButton label="Cancel incident" variant="danger" onConfirm={() => transition.mutateAsync(
              { to_status: "cancelled", reason: "cancelled from console", expected_version: i.row_version })} />
          )}
        </> : null} />
        {job && <JobStatus jobId={job} />}
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Card><div className="text-xs text-muted">Severity</div><Badge tone={i.severity === "P1" ? "bad" : "warn"}>{i.severity}</Badge></Card>
          <Card><div className="text-xs text-muted">Workflow</div><StatusBadge status={i.workflow_status} /></Card>
          <Card><div className="text-xs text-muted">Category</div><span className="break-all text-sm">{i.category ?? "—"}</span></Card>
          <Card><div className="text-xs text-muted">Symptom resource</div><span className="break-all text-xs">{String(i.symptom_resource?.source_id ?? "—")}</span></Card>
        </div>
        <Card>
          <KeyValue rows={[
            ["Trace", i.trace_id ? <Mono key="t">{i.trace_id}</Mono> : "—"],
            ["Task", i.task_id ? <Link key="k" className="text-accent" to={`/traces/${i.task_id}`}>{i.task_id}</Link> : "—"],
            ["LayerTrace state", <StatusBadge key="s" status={i.state} />],
            ["Alerts", <span key="a">{(i.alerts ?? []).length} ({(i.alerts ?? []).filter((a) => a.correlated).length} correlated by trace)</span>],
            ["Data reliability", <JsonBlock key="r" value={i.data_reliability} />],
          ]} />
        </Card>
        <div role="tablist" aria-label="Incident sections" className="flex flex-wrap gap-1 border-b border-line">
          {(["timeline", "evidence", "diagnosis", "reproductions", "patches"] as const).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
              className={`-mb-px border-b-2 px-3 py-1.5 text-sm capitalize ${tab === t ? "border-accent text-accent" : "border-transparent text-muted"}`}>{t}</button>
          ))}
        </div>
        {tab === "timeline" && <TimelineTab id={id} />}
        {tab === "evidence" && <EvidenceTab id={id} />}
        {tab === "diagnosis" && <DiagnosisTab id={id} />}
        {tab === "reproductions" && <ReproductionsTab id={id} />}
        {tab === "patches" && <PatchesTab id={id} />}
      </>
    )}</QueryState>
  );
}

function TimelineTab({ id }: { id: string }) {
  const timeline = useTimeline(id);
  return <Card title="Timeline"><QueryState query={timeline} empty={(t) => t.length ? null : <EmptyState title="No events" />}>{(t) => <Timeline items={t} />}</QueryState></Card>;
}

function EvidenceTab({ id }: { id: string }) {
  const evidence = useEvidence(id);
  return (
    <QueryState query={evidence}>{(e) => (
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`Supporting evidence${e.diagnosis_revision ? ` (rev ${e.diagnosis_revision})` : ""}`}>
          {e.supporting.length === 0 ? <EmptyState title="No cited evidence yet" /> : (
            <ul className="space-y-2 text-sm">{e.supporting.map((ev) => (
              <li key={ev.id} className="rounded border border-line p-2">
                <div className="flex flex-wrap items-center gap-2"><Mono>{shortId(ev.id)}</Mono><Badge>{ev.kind}</Badge><SourceTag sourceType={ev.source_type} />
                  {ev.source_expired && <Badge tone="warn">source expired</Badge>}</div>
                <div className="mt-1">{ev.claim ?? ev.source_ref}</div>
                {ev.location && ev.location.file ? <div className="text-xs">at <Mono>{String(ev.location.file)}:{String(ev.location.line)}</Mono></div> : null}
              </li>))}</ul>
          )}
        </Card>
        <div className="space-y-4">
          <Card title="Contradicting evidence">
            {e.contradicting.length === 0 ? <p className="text-sm text-muted">None found.</p> : (
              <ul className="space-y-1 text-sm">{e.contradicting.map((ev) => <li key={ev.id}><Mono>{shortId(ev.id)}</Mono> {ev.claim ?? ev.kind}</li>)}</ul>
            )}
          </Card>
          <Card title="Missing evidence">
            {e.missing.length === 0 ? <p className="text-sm text-muted">Nothing reported missing.</p> : (
              <ul className="list-disc space-y-1 pl-5 text-sm">{e.missing.map((m) => <li key={m}>{m}</li>)}</ul>
            )}
          </Card>
          <Card title="Related error events">
            <ul className="space-y-1 text-xs">{e.related_events.map((r, k) => (
              <li key={k}><Mono>{String(r.type)}</Mono> {String(r.service ?? "")} {timestamp(String(r.occurred_at))}</li>
            ))}</ul>
          </Card>
        </div>
      </div>
    )}</QueryState>
  );
}

function DiagnosisTab({ id }: { id: string }) {
  const diagnoses = useDiagnoses(id);
  return (
    <QueryState query={diagnoses} empty={(d) => d.length ? null : <EmptyState title="No diagnosis yet">Run a diagnosis to evaluate the rules (and the optional LLM).</EmptyState>}>{(list) => (
      <div className="space-y-4">
        <Card title="Latest diagnosis"><DiagnosisSummary d={list[0]} /></Card>
        {list.length > 1 && (
          <Card title="Revision history">
            <Table head={["Revision", "Assessment", "Generated by", "Created"]} rows={list.map((d) => [
              <Link key="r" className="text-accent" to={`/diagnoses/${d.id}`}>rev {d.revision}</Link>,
              <StatusBadge key="a" status={d.assessment} />, d.generated_by, timestamp(String(d.created_at)),
            ])} />
          </Card>
        )}
      </div>
    )}</QueryState>
  );
}

function ReproductionsTab({ id }: { id: string }) {
  const repros = useIncidentReproductions(id);
  return (
    <Card title="Reproductions">
      <QueryState query={repros} empty={(r) => r.length ? null : <EmptyState title="Not reproduced yet" />}>{(list) => (
        <Table head={["Reproduction", "Result", "Execution", "Runs", "Commit", "Created"]} rows={list.map((r) => [
          <Mono key="i">{shortId(r.id)}</Mono>, <StatusBadge key="r" status={r.result} />,
          <SourceTag key="e" sourceType={r.mode} executionMode={r.execution_mode} />, r.runs.length,
          <Mono key="c">{shortId(r.source_commit, 10)}</Mono>, timestamp(String(r.created_at)),
        ])} />
      )}</QueryState>
    </Card>
  );
}

function PatchesTab({ id }: { id: string }) {
  const patches = useIncidentPatches(id);
  return (
    <Card title="Patch candidates">
      <QueryState query={patches} empty={(p) => p.length ? null : <EmptyState title="No patch candidates" />}>{(list) => (
        <Table head={["Patch", "Status", "Risk", "Files", "Generated by", "Created"]} rows={list.map((p) => [
          <Link key="p" className="text-accent" to={`/patches/${p.id}`}>v{p.version} · {shortId(p.id)}</Link>,
          <StatusBadge key="s" status={p.status} />, <StatusBadge key="r" status={p.risk_level === "none" ? "passed" : p.risk_level} label={p.risk_level} />,
          p.files.join(", "), String(p.model_provenance.generated_by ?? "—"), timestamp(String(p.created_at)),
        ])} />
      )}</QueryState>
    </Card>
  );
}

export function DiagnosisPage() {
  const { id = "" } = useParams();
  const diagnosis = useDiagnosis(id);
  return (
    <QueryState query={diagnosis}>{(d) => (
      <>
        <PageTitle title={`Diagnosis rev ${d.revision}`} subtitle={<Link className="text-accent" to={`/incidents/${d.incident_id}`}>← incident</Link>} />
        <Card title="Assessment"><DiagnosisSummary d={d} /></Card>
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Rule candidates (LayerTrace revision pipeline)"><JsonBlock value={d.candidates} /></Card>
          <Card title="Model usage and validation"><JsonBlock value={d.llm} /></Card>
          <Card title="Impact"><JsonBlock value={{ observed: d.observed_impact, potential: d.potential_impact }} /></Card>
          <Card title="Inputs"><KeyValue rows={[["Window", `${timestamp(String(d.window_start))} → ${timestamp(String(d.window_end))}`],
            ["Rule versions", <JsonBlock key="v" value={d.rule_versions} />], ["Context truncated", String(d.context_truncated)]]} /></Card>
        </div>
      </>
    )}</QueryState>
  );
}
