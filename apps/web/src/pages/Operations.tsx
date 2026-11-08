import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  useAction, useAudit, useAuditIntegrity, useExperiments, useJobs, useRunners, useScenarios, useSecurityEvents,
  useSettings, type Accepted, type Experiment,
} from "../api/hooks";
import { JobStatus } from "../components/JobStatus";
import { PageTitle, hasRole, useRoles } from "../components/Layout";
import { IntegrationsCard } from "./Observe";
import {
  Badge, Card, ConfirmButton, EmptyState, JsonBlock, KeyValue, Mono, QueryState, Select, SourceTag, StatusBadge, Table,
  buttonClass,
} from "../components/ui";
import { useI18n } from "../i18n";
import { shortId, timestamp } from "../lib/format";

export function SecurityPage() {
  const { t, status } = useI18n();
  const [decision, setDecision] = useState("");
  const events = useSecurityEvents(decision);
  return (
    <>
      <PageTitle kicker={t("security.kicker")} title={t("security.title")} subtitle={t("security.subtitle")}
        actions={<>
          <Select label={t("security.decision")} value={decision} onChange={setDecision}
            options={[{ value: "", label: t("common.all") }, ...["allow", "ask", "deny", "error"].map((d) => ({ value: d, label: status(d) }))]} />
          <a className={`${buttonClass()} self-end`} href={`/api/v1/security/events/export?format=ocsf${decision ? `&decision=${decision}` : ""}`} target="_blank" rel="noreferrer">{t("security.exportOcsf")}</a>
        </>} />
      <QueryState query={events} empty={(p) => p.items.length ? null : <EmptyState title={t("security.empty")} />}>{(p) => (
        <Table minWidth={900} head={[t("security.colTime"), t("security.colTool"), t("security.colDecision"), t("security.colExecuted"), t("security.colRule"), t("security.colRisk"), t("security.colSource"), t("security.colTrace")]} rows={p.items.map((e) => [
          <span key="ti" className="font-mono text-xs">{timestamp(e.created_at)}</span>, <Mono key="t">{e.tool_name}</Mono>, <StatusBadge key="d" status={e.decision} />,
          <Badge key="x" tone={e.executed ? (e.decision === "deny" ? "hot" : "done") : "off"}>{e.executed ? t("security.executed") : t("security.notExecuted")}</Badge>,
          <span key="r" title={e.rule_ids.join("\n")} className="font-mono text-xs">{e.rule_id ?? "—"}</span>,
          <span key="k" className="font-mono text-xs">{e.risk_score ?? "—"}</span>,
          <span key="s" className="text-xs">{e.source} {e.provider_status !== "available" && <Badge tone="hot">{status(e.provider_status)}</Badge>}</span>,
          e.trace_id ? <Mono key="tr">{shortId(e.trace_id, 12)}</Mono> : "—",
        ])} />
      )}</QueryState>
    </>
  );
}

export function RunnersPage() {
  const { t, ago } = useI18n();
  const runners = useRunners();
  const jobs = useJobs("");
  const roles = useRoles();
  const revoke = useAction<{ id: string }, unknown>((b) => `/api/v1/runners/${b.id}/revoke`, [["runners"]]);
  return (
    <>
      <PageTitle kicker={t("runners.kicker")} title={t("runners.title")} subtitle={t("runners.subtitle")} />
      <Card index="01" title={t("runners.registered")}>
        <QueryState query={runners} empty={(r) => r.length ? null : <EmptyState title={t("runners.empty")}>{t("runners.emptyBody")}</EmptyState>}>{(list) => (
          <Table minWidth={900} head={[t("runners.colRunner"), t("runners.colStatus"), t("runners.colExecutor"), t("runners.colCapabilities"), t("runners.colRunning"), t("runners.colHeartbeat"), t("runners.colExpires"), ""]} rows={list.map((r) => [
            <b key="n">{r.name}</b>, <StatusBadge key="s" status={r.status} />,
            <Badge key="e" tone={r.executor_kind === "docker" ? "done" : "sim"}>{r.executor_kind === "docker" ? t("runners.docker") : t("runners.simulated")}</Badge>,
            <span key="c" className="font-mono text-xs">{r.capabilities.join(", ")}</span>, <span key="j" className="font-mono text-xs">{`${r.running_jobs}/${r.max_concurrency}`}</span>,
            <span key="h" title={timestamp(r.last_heartbeat_at)}>{ago(r.last_heartbeat_at)}</span>, <span key="x" className="font-mono text-xs">{timestamp(r.credential_expires_at)}</span>,
            hasRole(roles, "admin") && r.status !== "revoked"
              ? <ConfirmButton key="x" label={t("runners.revoke")} variant="danger" onConfirm={() => revoke.mutateAsync({ id: r.id })} /> : null,
          ])} />
        )}</QueryState>
      </Card>
      <Card index="02" title={t("runners.jobs")}>
        <QueryState query={jobs} empty={(p) => p.items.length ? null : <EmptyState title={t("runners.noJobs")} />}>{(p) => (
          <Table head={[t("runners.colJob"), t("runners.colKind"), t("runners.colExecutor"), t("runners.colStatus"), t("runners.colAttempts"), t("runners.colCreated"), t("runners.colError")]} rows={p.items.map((j) => [
            <Mono key="i">{shortId(j.id)}</Mono>, <span key="k" className="font-mono text-xs">{j.kind}</span>, j.executor, <StatusBadge key="s" status={j.status} />,
            <span key="a" className="font-mono text-xs">{`${j.attempts}/${j.max_attempts}`}</span>, <span key="c" className="font-mono text-xs">{timestamp(j.created_at)}</span>,
            j.error ? <span key="e" className="font-mono text-xs text-bad">{String(j.error.code ?? "")}</span> : "—",
          ])} />
        )}</QueryState>
      </Card>
    </>
  );
}

function useCountdown(deadline: string): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  return Math.max(0, Math.round((new Date(deadline).getTime() - now) / 1000));
}

function Countdown({ deadline, big = false }: { deadline: string; big?: boolean }) {
  const { t } = useI18n();
  const left = useCountdown(deadline);
  const text = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  return <span role="timer" aria-label={t("time.left")} className={`tabular ${big ? "font-wide text-7xl font-black leading-none tracking-tight sm:text-8xl" : "font-mono text-xs"}`}>{text}</span>;
}

const ACTIVE = ["preparing", "running", "restore_failed"];

function RunningExperiment({ e, onRestore, canOperate }: { e: Experiment; onRestore: () => Promise<unknown>; canOperate: boolean }) {
  const { t, status } = useI18n();
  return (
    <Card variant="signal">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-[13px] font-extrabold uppercase">{t("lab.runningNow", { id: e.scenario_id })}</span>
        <span className="flex gap-1"><SourceTag executionMode={e.execution_mode} /><Badge tone="progress" icon="">{status(e.status)}</Badge></span>
      </div>
      <div className="mt-2">{e.status === "restore_failed" ? <span className="font-wide text-4xl font-black">{status(e.status)}</span> : <Countdown deadline={e.deadline} big />}</div>
      <div className="mt-2 font-mono text-xs">{t("lab.autoRestore", { at: timestamp(e.deadline) })} · {e.created_by}</div>
      {e.failure_reason && <div className="mt-1 text-sm font-semibold">{e.failure_reason}</div>}
      {canOperate && (
        <div className="mt-3 [&_button]:border-accent-ink">
          <ConfirmButton label={t("lab.restoreNow")} variant="danger" onConfirm={onRestore} />
        </div>
      )}
    </Card>
  );
}

export function FaultLabPage() {
  const { t, status, scenario } = useI18n();
  const scenarios = useScenarios();
  const experiments = useExperiments();
  const roles = useRoles();
  const canOperate = hasRole(roles, "operator");
  const [job, setJob] = useState<string | null>(null);
  const start = useAction<{ scenario_id: string }, Accepted>("/api/v1/lab/experiments", [["experiments"]]);
  const restore = useAction<{ id: string }, unknown>((b) => `/api/v1/lab/experiments/${b.id}/restore`, [["experiments"]]);
  const active = experiments.data?.find((e) => ACTIVE.includes(e.status));
  return (
    <>
      <div className="grid gap-6 lg:grid-cols-12 lg:items-end">
        <div className={active ? "lg:col-span-7" : "lg:col-span-12"}>
          <PageTitle kicker={t("lab.kicker")} title={t("lab.title")} subtitle={t("lab.subtitle")} />
        </div>
        {active && <div className="lg:col-span-5"><RunningExperiment e={active} canOperate={canOperate} onRestore={() => restore.mutateAsync({ id: active.id })} /></div>}
      </div>
      {job && <JobStatus jobId={job} />}
      <Card index="01" title={t("lab.scenarios")} actions={<span className="font-mono text-xs uppercase">{t("lab.scenariosHint")}</span>}>
        <QueryState query={scenarios}>{(list) => (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
            {list.map((s) => {
              const running = active?.scenario_id === s.id;
              return (
                <div key={s.id} className={`flex min-w-0 flex-col gap-2 bg-panel p-4 ${running ? "border-[3px] border-accent" : "border-2 border-line"}`}>
                  <div className="flex items-center justify-between gap-2"><span className="font-mono text-xs">{s.id}</span><Badge tone={running ? "hot" : "off"} icon="">{running ? status("running") : status(s.kind)}</Badge></div>
                  <div className="font-cond text-[21px] font-extrabold leading-tight" title={s.title}>{scenario(s.id, s.title)}</div>
                  <div className="font-mono text-xs">{s.service} · {t("lab.maxTtl", { n: s.max_ttl_seconds })}</div>
                  <div className="mt-auto pt-1">
                    {canOperate && !running && (
                      <ConfirmButton label={t("lab.inject")} disabled={!s.ready || Boolean(active)} description={t("lab.ttl", { n: s.max_ttl_seconds })}
                        onConfirm={async () => setJob((await start.mutateAsync({ scenario_id: s.id })).job_id)} />
                    )}
                  </div>
                  <div className="font-mono text-xs text-muted">{s.ready ? t("lab.ready", { execution: status(s.execution) }) : t("lab.blocked", { reason: s.blockers.join("; ") })}</div>
                </div>
              );
            })}
          </div>
        )}</QueryState>
      </Card>
      <Card index="02" title={t("lab.experiments")}>
        <QueryState query={experiments} empty={(e) => e.length ? null : <EmptyState title={t("lab.empty")} />}>{(list) => (
          <Table minWidth={900} head={[t("lab.colExperiment"), t("lab.colScenario"), t("lab.colStatus"), t("lab.colExecution"), t("lab.colRestoreIn"), t("lab.colBy"), t("lab.colEvidence"), ""]} rows={list.map((e) => [
            <Mono key="i">{shortId(e.id)}</Mono>, <span key="s" className="font-mono text-xs">{e.scenario_id}</span>, <StatusBadge key="st" status={e.status} />, <SourceTag key="m" executionMode={e.execution_mode} />,
            ["preparing", "running"].includes(e.status) ? <Countdown key="c" deadline={e.deadline} /> : "—", e.created_by,
            e.failure_reason ? <span key="f" className="text-xs text-bad">{e.failure_reason}</span> : <span key="f" className="font-mono text-xs">{String(e.inject_result.faulty_commit ?? "").slice(0, 10)}</span>,
            canOperate && ACTIVE.includes(e.status)
              ? <ConfirmButton key="r" label={t("lab.restore")} variant="danger" onConfirm={() => restore.mutateAsync({ id: e.id })} /> : null,
          ])} />
        )}</QueryState>
      </Card>
    </>
  );
}

export function SettingsPage() {
  const { t } = useI18n();
  const settings = useSettings();
  const integrity = useAuditIntegrity();
  const audit = useAudit();
  return (
    <>
      <PageTitle kicker={t("settings.kicker")} title={t("settings.title")} subtitle={t("settings.subtitle")} />
      <QueryState query={integrity}>{(i) => (
        <div className="grid gap-7 lg:grid-cols-12">
          <Card variant={i.ok ? "ink" : "signal"} className="lg:col-span-4">
            <div className="font-mono text-xs uppercase opacity-70">{t("settings.integrity")}</div>
            <div className="font-wide text-5xl font-black uppercase leading-tight">{i.ok ? t("settings.intact") : t("settings.tampered")}</div>
            <div className="mt-1 font-mono text-xs">{t("settings.rows")}: {i.total}</div>
          </Card>
          <Card index="01" title={t("settings.integrity")} className="lg:col-span-8">
            <KeyValue rows={[[t("settings.status"), <StatusBadge key="s" status={i.ok ? "intact" : "tampered"} />],
              [t("settings.rows"), i.total], [t("settings.origin"), String(i.chain_origin_seq ?? "—")], [t("settings.firstFailure"), String(i.tampered_at ?? "—")],
              [t("settings.reason"), i.reason ?? "—"], [t("settings.scope"), i.scope ?? "—"], [t("settings.checked"), timestamp(i.last_verified_at)]]} />
          </Card>
        </div>
      )}</QueryState>
      <Card index="02" title={t("settings.log")}>
        <QueryState query={audit} empty={(p) => p.items.length ? null : <EmptyState title={t("settings.empty")} />}>{(p) => (
          <Table minWidth={860} head={[t("settings.colSeq"), t("settings.colTime"), t("settings.colActor"), t("settings.colAction"), t("settings.colEntity"), t("settings.colDecision"), t("settings.colHash")]} rows={p.items.map((a) => [
            <span key="q" className="font-mono text-xs">{a.seq}</span>, <span key="t" className="font-mono text-xs">{timestamp(a.created_at)}</span>, a.actor_id, <Mono key="a">{a.action}</Mono>,
            <span key="e" className="font-mono text-xs">{`${a.entity_type} ${shortId(a.entity_id)}`}</span>, a.decision ?? "—", <Mono key="h">{a.row_hash.slice(0, 12)}</Mono>,
          ])} />
        )}</QueryState>
      </Card>
      <div className="grid gap-7 xl:grid-cols-3">
        <Card index="03" title={t("settings.config")} className="xl:col-span-2"><QueryState query={settings}>{(s) => <JsonBlock value={s} />}</QueryState></Card>
        <IntegrationsCard index="04" />
      </div>
      <p className="font-mono text-xs text-muted"><Link to="/runners">{t("nav.runners")}</Link> · <Link to="/security">{t("nav.security")}</Link></p>
    </>
  );
}
