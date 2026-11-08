import { useEffect, useState } from "react";
import {
  useAction, useAudit, useAuditIntegrity, useExperiments, useJobs, useRunners, useScenarios, useSecurityEvents,
  useSettings, type Accepted,
} from "../api/hooks";
import { JobStatus } from "../components/JobStatus";
import { PageTitle, hasRole, useRoles } from "../components/Layout";
import { IntegrationsCard } from "./Observe";
import {
  Badge, Card, ConfirmButton, EmptyState, JsonBlock, KeyValue, Mono, QueryState, SourceTag, StatusBadge, Table,
} from "../components/ui";
import { ago, shortId, timestamp } from "../lib/format";

export function SecurityPage() {
  const [decision, setDecision] = useState("");
  const events = useSecurityEvents(decision);
  return (
    <>
      <PageTitle title="Security Events" subtitle="AI Aegis decisions at the agent's tool boundary. 'executed' reflects what actually happened."
        actions={<label className="text-sm">Decision{" "}
          <select value={decision} onChange={(e) => setDecision(e.target.value)} className="rounded border border-line bg-panel px-1 py-0.5">
            <option value="">all</option><option>allow</option><option>ask</option><option>deny</option><option>error</option>
          </select></label>} />
      <Card>
        <QueryState query={events} empty={(p) => p.items.length ? null : <EmptyState title="No security decisions recorded" />}>{(p) => (
          <Table head={["Time", "Tool", "Decision", "Executed", "Rule", "Risk", "Source", "Trace"]} rows={p.items.map((e) => [
            timestamp(e.created_at), <Mono key="t">{e.tool_name}</Mono>, <StatusBadge key="d" status={e.decision} />,
            <Badge key="x" tone={e.executed ? (e.decision === "deny" ? "bad" : "ok") : "muted"}>{e.executed ? "executed" : "not executed"}</Badge>,
            <span key="r" title={e.rule_ids.join("\n")} className="text-xs">{e.rule_id ?? "—"}</span>, e.risk_score ?? "—",
            <span key="s" className="text-xs">{e.source} {e.provider_status !== "available" && <Badge tone="warn">{e.provider_status}</Badge>}</span>,
            e.trace_id ? <Mono key="tr">{shortId(e.trace_id, 12)}</Mono> : "—",
          ])} />
        )}</QueryState>
      </Card>
    </>
  );
}

export function RunnersPage() {
  const runners = useRunners();
  const jobs = useJobs("");
  const roles = useRoles();
  const revoke = useAction<{ id: string }, unknown>((b) => `/api/v1/runners/${b.id}/revoke`, [["runners"]]);
  return (
    <>
      <PageTitle title="Runner Status" subtitle="Only remote trusted runners touch Docker. Simulated runners exercise the protocol but never produce verified results." />
      <Card title="Registered runners">
        <QueryState query={runners} empty={(r) => r.length ? null : <EmptyState title="No lab runner registered">
          Start <Mono>ghosttrace-runner --executor docker</Mono> on the lab host with <Mono>RUNNER_REGISTRATION_SECRET</Mono>.</EmptyState>}>{(list) => (
          <Table head={["Runner", "Status", "Executor", "Capabilities", "Running", "Last heartbeat", "Credential expires", ""]} rows={list.map((r) => [
            <b key="n">{r.name}</b>, <StatusBadge key="s" status={r.status} />,
            <Badge key="e" tone={r.executor_kind === "docker" ? "ok" : "warn"}>{r.executor_kind === "docker" ? "docker (real)" : "simulated"}</Badge>,
            <span key="c" className="text-xs">{r.capabilities.join(", ")}</span>, `${r.running_jobs}/${r.max_concurrency}`,
            <span key="h" title={timestamp(r.last_heartbeat_at)}>{ago(r.last_heartbeat_at)}</span>, timestamp(r.credential_expires_at),
            hasRole(roles, "admin") && r.status !== "revoked"
              ? <ConfirmButton key="x" label="Revoke" variant="danger" onConfirm={() => revoke.mutateAsync({ id: r.id })} /> : null,
          ])} />
        )}</QueryState>
      </Card>
      <Card title="Jobs">
        <QueryState query={jobs} empty={(p) => p.items.length ? null : <EmptyState title="No jobs yet" />}>{(p) => (
          <Table head={["Job", "Kind", "Executor", "Status", "Attempts", "Created", "Error"]} rows={p.items.map((j) => [
            <Mono key="i">{shortId(j.id)}</Mono>, j.kind, j.executor, <StatusBadge key="s" status={j.status} />,
            `${j.attempts}/${j.max_attempts}`, timestamp(j.created_at), j.error ? <span key="e" className="text-xs text-bad">{String(j.error.code ?? "")}</span> : "—",
          ])} />
        )}</QueryState>
      </Card>
    </>
  );
}

function Countdown({ deadline }: { deadline: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const left = Math.max(0, Math.round((new Date(deadline).getTime() - now) / 1000));
  return <span className="tabular-nums" aria-label="time until automatic restore">{Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</span>;
}

export function FaultLabPage() {
  const scenarios = useScenarios();
  const experiments = useExperiments();
  const roles = useRoles();
  const [job, setJob] = useState<string | null>(null);
  const start = useAction<{ scenario_id: string }, Accepted>("/api/v1/lab/experiments", [["experiments"]]);
  const restore = useAction<{ id: string }, unknown>((b) => `/api/v1/lab/experiments/${b.id}/restore`, [["experiments"]]);
  return (
    <>
      <PageTitle title="Fault Lab" subtitle="Bounded faults on containers labelled ghosttrace.lab=true only. Every experiment has a deadline and an independent restore." />
      {job && <JobStatus jobId={job} />}
      <Card title="Scenarios">
        <QueryState query={scenarios}>{(list) => (
          <Table head={["Scenario", "Service", "Kind", "Max TTL", "Readiness", ""]} rows={list.map((s) => [
            <span key="t"><b>{s.id}</b> {s.title}</span>, s.service, s.kind, `${s.max_ttl_seconds}s`,
            s.ready ? <Badge key="r" tone="ok">{`ready (${s.execution})`}</Badge> : <span key="r" className="text-xs text-warn">{s.blockers.join("; ")}</span>,
            hasRole(roles, "operator") ? <ConfirmButton key="b" label="Inject" disabled={!s.ready} description={`TTL ≤ ${s.max_ttl_seconds}s`}
              onConfirm={async () => setJob((await start.mutateAsync({ scenario_id: s.id })).job_id)} /> : null,
          ])} />
        )}</QueryState>
      </Card>
      <Card title="Experiments">
        <QueryState query={experiments} empty={(e) => e.length ? null : <EmptyState title="No experiments yet" />}>{(list) => (
          <Table head={["Experiment", "Scenario", "Status", "Execution", "Restore in", "Created by", "Evidence", ""]} rows={list.map((e) => [
            <Mono key="i">{shortId(e.id)}</Mono>, e.scenario_id, <StatusBadge key="s" status={e.status} />, <SourceTag key="m" executionMode={e.execution_mode} />,
            ["preparing", "running"].includes(e.status) ? <Countdown key="c" deadline={e.deadline} /> : "—", e.created_by,
            e.failure_reason ? <span key="f" className="text-xs text-bad">{e.failure_reason}</span> : <span key="f" className="text-xs">{String(e.inject_result.faulty_commit ?? "").slice(0, 10)}</span>,
            hasRole(roles, "operator") && ["preparing", "running", "restore_failed"].includes(e.status)
              ? <ConfirmButton key="r" label="Restore" variant="danger" onConfirm={() => restore.mutateAsync({ id: e.id })} /> : null,
          ])} />
        )}</QueryState>
      </Card>
    </>
  );
}

export function SettingsPage() {
  const settings = useSettings();
  const integrity = useAuditIntegrity();
  const audit = useAudit();
  return (
    <>
      <PageTitle title="Settings & Audit" subtitle="Read-only configuration view; secrets are never returned by the API." />
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Configuration" className="xl:col-span-2"><QueryState query={settings}>{(s) => <JsonBlock value={s} />}</QueryState></Card>
        <IntegrationsCard />
      </div>
      <Card title="Audit chain integrity (SHA-256, adapted from AI Aegis)">
        <QueryState query={integrity}>{(i) => (
          <KeyValue rows={[["Status", <StatusBadge key="s" status={i.ok ? "passed" : "failed"} label={i.ok ? "intact" : "tampered"} />],
            ["Rows", i.total], ["Origin seq", String(i.chain_origin_seq ?? "—")], ["First failure", String(i.tampered_at ?? "—")],
            ["Reason", i.reason ?? "—"], ["Scope", i.scope ?? "—"], ["Checked", timestamp(i.last_verified_at)]]} />
        )}</QueryState>
      </Card>
      <Card title="Audit log">
        <QueryState query={audit} empty={(p) => p.items.length ? null : <EmptyState title="No audit entries" />}>{(p) => (
          <Table head={["Seq", "Time", "Actor", "Action", "Entity", "Decision", "Hash"]} rows={p.items.map((a) => [
            a.seq, timestamp(a.created_at), a.actor_id, <Mono key="a">{a.action}</Mono>, `${a.entity_type} ${shortId(a.entity_id)}`,
            a.decision ?? "—", <Mono key="h">{a.row_hash.slice(0, 12)}</Mono>,
          ])} />
        )}</QueryState>
      </Card>
    </>
  );
}
