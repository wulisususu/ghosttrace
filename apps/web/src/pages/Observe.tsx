import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  useIncidents, useIntegrations, useOverview, useSources, useTargets, useTasks, useTrace, type Span,
} from "../api/hooks";
import { PageTitle } from "../components/Layout";
import { TraceWaterfall } from "../components/TraceWaterfall";
import {
  Badge, Card, EmptyState, JsonBlock, KeyValue, Mono, QueryState, SourceTag, Stat, StatusBadge, Table,
} from "../components/ui";
import { ago, ms, shortId, timestamp } from "../lib/format";

export function DashboardPage() {
  const overview = useOverview();
  const incidents = useIncidents({ limit: "5" });
  return (
    <>
      <PageTitle title="Dashboard" subtitle="All numbers come from the GhostTrace database; nothing here is a demo placeholder." />
      <QueryState query={overview}>{(o) => (
        o.tasks.total === 0 && o.incidents.open === 0 && o.sources.total === 0 ? (
          <EmptyState title="No target has reported telemetry yet">
            Connect the support lab (OTLP to <Mono>/api/v1/otlp/v1/traces</Mono>, task events to <Mono>/api/v1/events:batch</Mono>) or
            start a Fault Lab experiment once a lab runner is online.
          </EmptyState>
        ) : (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-6">
            <Stat label="Agent tasks" value={o.tasks.total} hint={`${o.tasks.failed ?? 0} failed · ${o.tasks.running ?? 0} running`} to="/traces" />
            <Stat label="Open incidents" value={o.incidents.open} hint={Object.entries(o.incidents.by_severity).map(([k, v]) => `${k}: ${v}`).join(" · ") || "none"} to="/incidents" />
            <Stat label="Verified fixes" value={o.verified_fixes} hint={`real sandbox runs · ${o.simulated_verifications} simulated not counted`} to="/verifications" />
            <Stat label="Patches proposed" value={o.patches.proposed} hint={`${o.patches.applied_to_lab} applied to lab`} to="/patches" />
            <Stat label="Tool calls denied (24h)" value={o.security.denied_24h} hint={`executed after deny: ${o.security.executed_after_deny}`} to="/security" />
            <Stat label="Lab runners online" value={o.runners.online} hint={o.runners.real ? `${o.runners.real} real (docker)` : "no real runner"} to="/runners" />
          </div>
        )
      )}</QueryState>
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Recent incidents" className="xl:col-span-2" actions={<Link className="text-sm text-accent" to="/incidents">All incidents →</Link>}>
          <QueryState query={incidents} empty={(p) => p.items.length ? null : <EmptyState title="No incidents" />}>{(p) => (
            <Table head={["Incident", "Severity", "Workflow", "Last seen"]} rows={p.items.map((i) => [
              <Link key="t" className="text-accent hover:underline" to={`/incidents/${i.id}`}>{i.title ?? shortId(i.id)}</Link>,
              <Badge key="s" tone={i.severity === "P1" ? "bad" : "warn"}>{i.severity}</Badge>,
              <StatusBadge key="w" status={i.workflow_status} />,
              <span key="l" title={timestamp(i.last_seen)}>{ago(i.last_seen)}</span>,
            ])} />
          )}</QueryState>
        </Card>
        <IntegrationsCard />
      </div>
      <SourcesCard />
    </>
  );
}

export function IntegrationsCard() {
  const integrations = useIntegrations();
  return (
    <Card title="Integrations">
      <QueryState query={integrations}>{(items) => (
        <ul className="space-y-2 text-sm">
          {items.map((i) => (
            <li key={i.name} className="flex flex-col gap-0.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium">{i.name.replace(/_/g, " ")}</span>
                <StatusBadge status={i.status} />
              </div>
              {i.detail?.note ? <span className="text-xs text-muted">{String(i.detail.note)}</span> : null}
              {i.detail?.mode ? <span className="text-xs text-muted">mode: {String(i.detail.mode)}</span> : null}
            </li>
          ))}
        </ul>
      )}</QueryState>
    </Card>
  );
}

export function SourcesCard() {
  const sources = useSources();
  return (
    <Card title="Data sources" actions={<span className="text-xs text-muted">a silent source is never shown as healthy</span>}>
      <QueryState query={sources} empty={(s) => s.length ? null : <EmptyState title="No data source has reported yet" />}>{(items) => (
        <Table head={["Source", "State", "Last success", "Received", "Dropped / unresolved", "Gaps", "Error"]} rows={items.map((s) => [
          <span key="n"><b>{s.source_type}</b> <span className="text-muted">{s.source_instance}</span></span>,
          <StatusBadge key="st" status={s.state} />,
          <span key="l" title={timestamp(s.last_success_at)}>{ago(s.last_success_at)}</span>,
          s.received_count,
          `${s.dropped_count} / ${s.unresolved_count}`,
          s.data_gaps.length ? <span key="g" title={JSON.stringify(s.data_gaps.slice(-3))}>{s.data_gaps.length}</span> : "0",
          s.error_code ? <span key="e" className="text-bad">{s.error_code}</span> : "—",
        ])} />
      )}</QueryState>
    </Card>
  );
}

export function TargetsPage() {
  const targets = useTargets();
  return (
    <>
      <PageTitle title="Targets" subtitle="Diagnosed agent systems. Lab and production targets are strictly separated; repairs only ever reach lab targets." />
      <QueryState query={targets} empty={(p) => p.items.length ? null : <EmptyState title="No targets registered" />}>{(p) => (
        <div className="grid gap-4 lg:grid-cols-2">
          {p.items.map((t) => (
            <Card key={t.id} title={t.name} actions={<><Badge tone={t.environment === "lab" ? "warn" : "info"}>{t.environment}</Badge><Badge>{t.kind}</Badge></>}>
              <KeyValue rows={[
                ["Code", <Mono key="c">{t.code_ref}</Mono>],
                ["Lab repository", t.lab_repo_path ? <Mono key="l">{t.lab_repo_path}</Mono> : "—"],
                ["Allowed repair paths", <div key="a" className="flex flex-wrap gap-1">{t.allowed_paths.map((a) => <Mono key={a}>{a}</Mono>)}</div>],
                ["Endpoints", <JsonBlock key="e" value={t.endpoints} />],
                ["Updated", timestamp(t.updated_at)],
              ]} />
            </Card>
          ))}
        </div>
      )}</QueryState>
      <div className="grid gap-4 xl:grid-cols-3">
        <div className="min-w-0 xl:col-span-2"><SourcesCard /></div>
        <IntegrationsCard />
      </div>
    </>
  );
}

export function TracesPage() {
  const [status, setStatus] = useState("");
  const tasks = useTasks(status);
  return (
    <>
      <PageTitle title="Agent Traces" subtitle="One row per user task, projected from real task events (LayerTrace task projection)."
        actions={
          <label className="text-sm">Status{" "}
            <select value={status} onChange={(e) => setStatus(e.target.value)} className="rounded border border-line bg-panel px-1 py-0.5">
              <option value="">all</option><option>succeeded</option><option>failed</option><option>running</option>
            </select>
          </label>
        } />
      <Card>
        <QueryState query={tasks} empty={(p) => p.items.length ? null : <EmptyState title="No tasks recorded yet" />}>{(p) => (
          <Table head={["Task", "Status", "Started", "Duration", "Error", "Trace", "Provenance"]} rows={p.items.map((t) => [
            t.trace_id ? <Link key="t" className="text-accent hover:underline" to={`/traces/${t.task_id}`}>{shortId(t.task_id, 18)}</Link> : shortId(t.task_id, 18),
            <StatusBadge key="s" status={t.status} />,
            <span key="st" title={timestamp(t.started_at)}>{ago(t.started_at)}</span>,
            ms(t.duration_ms),
            t.error_class ?? "—",
            t.trace_id ? <Mono key="tr">{shortId(t.trace_id, 12)}</Mono> : "—",
            t.provenance,
          ])} />
        )}</QueryState>
      </Card>
    </>
  );
}

export function TraceDetailPage() {
  const { taskId = "" } = useParams();
  const trace = useTrace(taskId);
  const [selected, setSelected] = useState<Span | null>(null);
  return (
    <>
      <PageTitle title="Trace" subtitle={<>task <Mono>{taskId}</Mono></>} />
      <QueryState query={trace}>{(t) => (
        <div className="grid gap-4 xl:grid-cols-3">
          <Card title={<>Waterfall · <Mono>{t.trace_id}</Mono></>} className="xl:col-span-2">
            <TraceWaterfall spans={t.spans} onSelect={setSelected} />
          </Card>
          <Card title="Span detail">
            {selected ? (
              <div className="space-y-3">
                <KeyValue rows={[
                  ["Service", selected.service ?? "—"], ["Name", selected.name], ["Kind", selected.kind ?? "—"],
                  ["Duration", ms(selected.duration_ms)], ["HTTP status", selected.http_status ?? "—"],
                  ["Tool", selected.tool_name ?? "—"], ["Error class", selected.error_class ?? "—"],
                  ["Source", <SourceTag key="s" sourceType={selected.source_type} />],
                ]} />
                {(selected.exceptions ?? []).map((ex, i) => (
                  <div key={i} className="rounded border border-bad/40 p-2">
                    <div className="font-medium text-bad">✕ {String(ex.type)}</div>
                    <div className="text-xs text-muted">{String(ex.message ?? "")}</div>
                    <ol className="mt-1 space-y-0.5 font-mono text-[11px]">
                      {((ex.frames as { file: string; line: number; function: string }[]) ?? []).slice(-8).map((f, j) => (
                        <li key={j}>{f.file}:{f.line} in {f.function}</li>
                      ))}
                    </ol>
                  </div>
                ))}
              </div>
            ) : <p className="text-sm text-muted">Select a span in the waterfall.</p>}
          </Card>
          <Card title="Related events" className="xl:col-span-3">
            <Table head={["Time", "Type", "Service", "Severity", "Source"]} rows={t.events.map((e, i) => [
              timestamp(String(e.occurred_at)), <Mono key={`t${i}`}>{String(e.type)}</Mono>, String(e.service ?? "—"),
              <StatusBadge key={`s${i}`} status={String(e.severity) === "error" ? "failed" : "info"} label={String(e.severity)} />,
              <SourceTag key={`src${i}`} sourceType={String(e.source_type)} />,
            ])} empty={<EmptyState title="No other events in this trace" />} />
          </Card>
        </div>
      )}</QueryState>
    </>
  );
}
