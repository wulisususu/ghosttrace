import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  useAction, useIncidents, useIntegrations, useOverview, useSources, useTargets, useTasks, useTrace,
  useUnresolvedIdentities, type Overview, type Span,
} from "../api/hooks";
import { PageTitle, hasRole, useRoles } from "../components/Layout";
import { TraceWaterfall } from "../components/TraceWaterfall";
import {
  Badge, Card, ConfirmButton, EmptyState, JsonBlock, KeyValue, Mono, QueryState, Segmented, SourceTag,
  Stat, StatusBadge, Table, buttonClass,
} from "../components/ui";
import { useI18n } from "../i18n";
import { ms, shortId, timestamp } from "../lib/format";

const PIPELINE = ["detected", "investigating", "reproduced", "patch_proposed", "verifying", "awaiting_approval", "resolved"];

function Headline({ o }: { o: Overview }) {
  const { t } = useI18n();
  const open = o.incidents.open_business ?? o.incidents.open; // security events are counted apart
  const first = open === 0 ? t("overview.headlineNone") : open === 1 ? t("overview.headlineOpenOne") : t("overview.headlineOpen", { n: open });
  const second = o.verified_fixes > 0 ? t("overview.verifiedSome", { n: o.verified_fixes }) : t("overview.verifiedNone");
  return <h1 className="font-wide text-[38px] font-black leading-[0.98] tracking-tight sm:text-6xl">{first}<br />{second}</h1>;
}

export function DashboardPage() {
  const { t, ago, incidentTitle } = useI18n();
  const overview = useOverview();
  const incidents = useIncidents({ limit: "5", state: "open" });
  return (
    <QueryState query={overview}>{(o) => {
      const awaiting = o.incidents.by_workflow.awaiting_approval ?? 0;
      const empty = o.tasks.total === 0 && o.incidents.open === 0 && o.sources.total === 0;
      return (
        <>
          <div className="grid gap-6 lg:grid-cols-12 lg:items-end">
            <div className="min-w-0 lg:col-span-7">
              <div className="mb-2 font-mono text-xs uppercase">{t("overview.kicker")}</div>
              <Headline o={o} />
            </div>
            <div className="flex min-w-0 flex-col gap-3 lg:col-span-5">
              {o.runners.real === 0 && (
                <div className="scope-invert p-4 text-[13.5px]">
                  <b className="text-accent">{o.runners.online > 0 ? t("overview.simTitle") : t("overview.noRunnerTitle")}</b>{" "}
                  {o.runners.online > 0 ? t("overview.simBody") : t("overview.noRunnerBody")}{" "}
                  <Link to="/runners" className="underline">{t("overview.connectRunner")}</Link>
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <a className={buttonClass()} href="/api/v1/security/events/export?format=ocsf" target="_blank" rel="noreferrer">{t("overview.exportOcsf")}</a>
                <Link className={buttonClass()} to="/guide">{t("overview.openGuide")} →</Link>
                <Link className={buttonClass("primary")} to="/lab">{t("overview.openLab")} →</Link>
              </div>
            </div>
          </div>

          {empty ? (
            <EmptyState title={t("overview.emptyTitle")}>{t("overview.emptyBody")}</EmptyState>
          ) : (
            <>
              <div className="grid gap-x-6 gap-y-4 md:grid-cols-12">
                <div className="md:col-span-4">
                  <Stat highlight={(o.incidents.open_business ?? o.incidents.open) > 0} label={`01 ${t("overview.kOpen")}`}
                    value={o.incidents.open_business ?? o.incidents.open} to="/incidents?kind=business"
                    hint={<>
                      {awaiting ? t("overview.kOpenNote", { n: awaiting }) : t("overview.kOpenNoneNote")}
                      {o.incidents.security && (
                        <Link to="/incidents?kind=security&state=" className="mt-0.5 block" data-testid="security-apart">
                          {t("overview.kSecurityNote", { open: o.incidents.security.open, contained: o.incidents.security.contained })}
                        </Link>
                      )}
                    </>} />
                </div>
                <div className="grid gap-x-6 gap-y-4 sm:grid-cols-3 md:col-span-8">
                  <Stat label={`02 ${t("overview.kVerified")}`} value={o.verified_fixes} dim={o.verified_fixes === 0} hint={t("overview.kVerifiedNote")} to="/verifications" />
                  <Stat label={`03 ${t("overview.kSim")}`} value={o.simulated_verifications} hint={t("overview.kSimNote")} to="/verifications" />
                  <Stat label={`04 ${t("overview.kDenied")}`} value={o.security.denied_24h} hint={t("overview.kDeniedNote", { n: o.security.executed_after_deny })} to="/security" />
                </div>
              </div>
              <div className="grid gap-x-6 gap-y-4 sm:grid-cols-3">
                <Stat label={t("overview.kTasks")} value={o.tasks.total} to="/traces"
                  hint={t("overview.kTasksNote", { failed: o.tasks.failed ?? 0, running: o.tasks.running ?? 0 })} />
                <Stat label={t("overview.kPatches")} value={o.patches.proposed} to="/patches" hint={t("overview.kPatchesNote", { applied: o.patches.applied_to_lab })} />
                <Stat label={t("overview.kRunners")} value={o.runners.online} to="/runners" hint={t("overview.kRunnersNote", { real: o.runners.real })} />
              </div>

              <Card index="05" title={t("overview.pipeline")} actions={<span className="font-mono text-xs uppercase">{t("overview.pipelineHint")}</span>}>
                <Pipeline counts={o.incidents.by_workflow} />
              </Card>
            </>
          )}

          <div className="grid gap-7 lg:grid-cols-12">
            <Card index="06" title={t("overview.recent")} className="lg:col-span-8"
              actions={<Link to="/incidents" className="font-semibold">{t("overview.allIncidents")} →</Link>}>
              <QueryState query={incidents} empty={(p) => p.items.length ? null : <EmptyState title={t("overview.noIncidents")} />}>{(p) => (
                <ul className="flex flex-col">
                  {p.items.map((i) => (
                    <li key={i.id} className="grid gap-x-4 gap-y-1 border-b border-line py-4 sm:grid-cols-[64px_minmax(0,1fr)_auto] sm:items-baseline">
                      <span className="font-mono text-xs">{i.severity}</span>
                      <div className="min-w-0">
                        <Link to={`/incidents/${i.id}`} className="block break-words font-cond text-2xl font-extrabold leading-tight no-underline hover:underline" title={i.title ?? undefined}>{i.title ? incidentTitle(i.title) : shortId(i.id)}</Link>
                        <div className="mt-1 font-mono text-xs">{i.category ?? "—"} · <span title={timestamp(i.last_seen)}>{ago(i.last_seen)}</span></div>
                      </div>
                      <span><StatusBadge status={i.workflow_status} /></span>
                    </li>
                  ))}
                </ul>
              )}</QueryState>
            </Card>
            <div className="flex min-w-0 flex-col gap-7 lg:col-span-4">
              <SourceList />
              <IntegrationsCard index="08" />
            </div>
          </div>
        </>
      );
    }}</QueryState>
  );
}

function Pipeline({ counts }: { counts: Record<string, number> }) {
  const { status } = useI18n();
  return (
    <div className="grid grid-cols-2 border-b border-line sm:grid-cols-4 lg:grid-cols-7">
      {PIPELINE.map((stage) => {
        const n = counts[stage] ?? 0;
        return (
          <Link key={stage} to={`/incidents?workflow_status=${stage}`} className="min-w-0 border-b border-r border-hair px-3 py-3 no-underline hover:bg-sunken lg:border-b-0">
            <div className="truncate font-mono text-xs uppercase">{status(stage)}</div>
            <div className={`font-wide text-4xl font-black leading-tight tabular ${n === 0 ? "text-muted" : ""}`}>{n}</div>
          </Link>
        );
      })}
    </div>
  );
}

function SourceList() {
  const { t } = useI18n();
  const sources = useSources();
  return (
    <Card index="07" title={t("overview.sources")}>
      <QueryState query={sources} empty={(s) => s.length ? null : <EmptyState title={t("sources.empty")} />}>{(items) => (
        <ul className="flex flex-col">
          {items.map((s) => (
            <li key={`${s.source_type}/${s.source_instance}`} className="flex items-baseline justify-between gap-3 border-b border-hair py-2">
              <span className="min-w-0 truncate">{s.source_type} <span className="font-mono text-xs text-muted">{s.source_instance}</span></span>
              <StatusBadge status={s.state} />
            </li>
          ))}
        </ul>
      )}</QueryState>
      <p className="mt-2 font-mono text-xs text-muted">{t("overview.sourcesHint")}</p>
    </Card>
  );
}

export function IntegrationsCard({ index }: { index?: string }) {
  const { t, integrationName, integrationNote } = useI18n();
  const integrations = useIntegrations();
  return (
    <Card index={index} title={t("integrations.title")}>
      <QueryState query={integrations}>{(items) => (
        <ul className="flex flex-col">
          {items.map((i) => (
            <li key={i.name} className="flex flex-col gap-0.5 border-b border-hair py-2">
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-semibold">{integrationName(i.name)}</span>
                <StatusBadge status={i.status} />
              </div>
              {i.detail?.note ? <span className="text-xs text-muted">{integrationNote(String(i.detail.note))}</span> : null}
              {i.detail?.mode ? <span className="font-mono text-xs text-muted">{t("integrations.mode", { mode: String(i.detail.mode) })}</span> : null}
            </li>
          ))}
        </ul>
      )}</QueryState>
    </Card>
  );
}

export function SourcesCard() {
  const { t, ago } = useI18n();
  const sources = useSources();
  return (
    <Card title={t("sources.title")} actions={<span className="font-mono text-xs">{t("sources.hint")}</span>}>
      <QueryState query={sources} empty={(s) => s.length ? null : <EmptyState title={t("sources.empty")} />}>{(items) => (
        <Table head={[t("sources.colSource"), t("sources.colState"), t("sources.colLast"), t("sources.colReceived"), t("sources.colDropped"), t("sources.colGaps"), t("sources.colError")]} rows={items.map((s) => [
          <span key="n"><b>{s.source_type}</b> <span className="font-mono text-xs text-muted">{s.source_instance}</span></span>,
          <StatusBadge key="st" status={s.state} />,
          <span key="l" title={timestamp(s.last_success_at)}>{ago(s.last_success_at)}</span>,
          <span key="r" className="tabular">{s.received_count}</span>,
          <span key="d" className="tabular">{`${s.dropped_count} / ${s.unresolved_count}`}</span>,
          s.data_gaps.length ? <span key="g" title={JSON.stringify(s.data_gaps.slice(-3))}>{s.data_gaps.length}</span> : "0",
          s.error_code ? <span key="e" className="font-mono text-xs text-bad">{s.error_code}</span> : "—",
        ])} />
      )}</QueryState>
    </Card>
  );
}

type Reassociate = { namespace: string; external_id: string; resource_id: string };

/** Telemetry identities nothing resolves to yet. Suggestions are hints only; an operator confirms. */
export function UnresolvedIdentitiesCard() {
  const { t, status } = useI18n();
  const identities = useUnresolvedIdentities();
  const roles = useRoles();
  const confirm = useAction<Reassociate, unknown>("/api/v1/identities:reassociate", [["identities"], ["sources"], ["tasks"]]);
  return (
    <Card title={t("identities.title")} actions={<span className="font-mono text-xs">{t("identities.hint")}</span>}>
      <QueryState query={identities} empty={(d) => d.identities.length ? null : <EmptyState title={t("identities.empty")} />}>{(d) => (
        <div className="flex flex-col gap-2">
          <p className="text-sm">{t("identities.waiting", { n: d.unresolved_events })}</p>
          <Table head={[t("identities.colIdentity"), t("identities.colEvents"), t("identities.colSuggestions"), t("identities.colConfirm")]} rows={d.identities.map((i) => [
            <span key="i" className="break-all"><span className="text-muted">{i.namespace}</span> <Mono>{i.external_id ?? "—"}</Mono></span>,
            i.event_count,
            i.suggestions.length
              ? <ul key="s" className="space-y-0.5 text-xs">{i.suggestions.map((s) => (
                  <li key={s.resource_id}><b>{s.display_name}</b> {s.kind ? <Badge icon="">{s.kind}</Badge> : null} <span className="text-muted">{s.reason}</span></li>
                ))}</ul>
              : <span key="s" className="text-muted">{t("identities.noSuggestion")}</span>,
            i.candidates.length && hasRole(roles, "operator") && i.namespace && i.external_id
              ? <div key="c" className="flex flex-col gap-1">{i.candidates.map((c) => (
                  <ConfirmButton key={c.resource_id} label={c.display_name ?? shortId(c.resource_id)}
                    description={t("identities.confirmDescription", { id: i.external_id ?? "", kind: status(c.kind), via: c.via })}
                    onConfirm={() => confirm.mutateAsync({ namespace: i.namespace as string, external_id: i.external_id as string, resource_id: c.resource_id })} />
                ))}</div>
              : <span key="c" className="text-muted">{i.candidates.length ? t("identities.needsOperator") : t("identities.noCandidate")}</span>,
          ])} />
        </div>
      )}</QueryState>
    </Card>
  );
}

export function TargetsPage() {
  const { t } = useI18n();
  const targets = useTargets();
  return (
    <>
      <PageTitle kicker={t("targets.kicker")} title={t("targets.title")} subtitle={t("targets.subtitle")} />
      <QueryState query={targets} empty={(p) => p.items.length ? null : <EmptyState title={t("targets.empty")} />}>{(p) => (
        <div className="grid gap-7 lg:grid-cols-2">
          {p.items.map((tg) => (
            <Card key={tg.id} title={tg.name} actions={<><Badge tone={tg.environment === "lab" ? "hot" : "progress"} icon="">{tg.environment}</Badge><Badge icon="">{tg.kind}</Badge></>}>
              <KeyValue rows={[
                [t("targets.code"), <Mono key="c">{tg.code_ref}</Mono>],
                [t("targets.labRepo"), tg.lab_repo_path ? <Mono key="l">{tg.lab_repo_path}</Mono> : "—"],
                [t("targets.allowedPaths"), <div key="a" className="flex flex-wrap gap-1">{tg.allowed_paths.map((a) => <Mono key={a}>{a}</Mono>)}</div>],
                [t("targets.endpoints"), <JsonBlock key="e" value={tg.endpoints} />],
                [t("targets.updated"), timestamp(tg.updated_at)],
              ]} />
            </Card>
          ))}
        </div>
      )}</QueryState>
      <div className="grid gap-7 xl:grid-cols-3">
        <div className="min-w-0 xl:col-span-2"><SourcesCard /></div>
        <IntegrationsCard />
      </div>
      <UnresolvedIdentitiesCard />
    </>
  );
}

export function TracesPage() {
  const { t, ago, status: statusLabel } = useI18n();
  const [status, setStatus] = useState("");
  const tasks = useTasks(status);
  const overview = useOverview();
  const counts = overview.data ? [
    [t("traces.countTotal"), overview.data.tasks.total ?? 0, false],
    [t("traces.countFailed"), overview.data.tasks.failed ?? 0, true],
    [t("traces.countRunning"), overview.data.tasks.running ?? 0, false],
    [t("traces.countInterrupted"), overview.data.tasks.interrupted ?? 0, true],
  ] as [string, number, boolean][] : [];
  return (
    <>
      <div className="grid gap-6 lg:grid-cols-12 lg:items-end">
        <div className="min-w-0 lg:col-span-7">
          <div className="mb-1 font-mono text-xs uppercase">{t("traces.kicker")}</div>
          <h1 className="font-wide text-[34px] font-black leading-[1.02] tracking-tight sm:text-5xl">{t("traces.title")}</h1>
          <p className="mt-2 text-sm">{t("traces.subtitle")}</p>
        </div>
        {counts.length > 0 && (
          <div className="grid grid-cols-4 border-t-[3px] border-line lg:col-span-5">
            {counts.map(([label, n, alert]) => (
              <div key={label} className="pr-2 pt-2.5">
                <div className="font-mono text-xs uppercase">{label}</div>
                <div className={`font-wide text-4xl font-black leading-tight tabular ${n === 0 ? "text-muted" : alert ? "text-bad" : ""}`}>{n}</div>
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3 border-t-[3px] border-line pt-4">
        <Segmented label={t("traces.status")} value={status} onChange={setStatus}
          options={[{ value: "", label: t("common.all") }, ...["failed", "running", "succeeded", "interrupted"].map((s) => ({ value: s, label: statusLabel(s) }))]} />
        <span className="ml-auto font-mono text-xs">{t("common.refreshedLive")}</span>
      </div>
      <QueryState query={tasks} empty={(p) => p.items.length ? null : <EmptyState title={t("traces.empty")} />}>{(p) => {
        const max = Math.max(1, ...p.items.map((x) => x.duration_ms ?? 0));
        return (
          <Table minWidth={900} head={[t("traces.colTask"), t("traces.colStatus"), t("traces.colStarted"), t("traces.colDuration"), t("traces.colError"), t("traces.colTrace"), t("traces.colProvenance")]} rows={p.items.map((task) => {
            const failed = ["failed", "timed_out", "interrupted"].includes(task.status);
            return [
              task.trace_id ? <Link key="t" className="font-semibold" to={`/traces/${task.task_id}`}>{shortId(task.task_id, 18)}</Link> : <span key="t">{shortId(task.task_id, 18)}</span>,
              <StatusBadge key="s" status={task.status} />,
              <span key="st" className="font-mono text-xs" title={timestamp(task.started_at)}>{ago(task.started_at)}</span>,
              <div key="d" className="flex min-w-[180px] items-center gap-2">
                <div className="relative h-2.5 flex-1 bg-sunken"><div className={`absolute inset-y-0 left-0 ${failed ? "bg-accent" : "bg-fg"}`} style={{ width: `${Math.max(2, ((task.duration_ms ?? 0) / max) * 100)}%` }} /></div>
                <span className="w-16 text-right font-mono text-xs">{ms(task.duration_ms)}</span>
              </div>,
              <span key="e" className="font-mono text-xs">{task.error_class ?? "—"}</span>,
              task.trace_id ? <Mono key="tr">{shortId(task.trace_id, 12)}</Mono> : "—",
              <StatusBadge key="p" status={task.provenance} />,
            ];
          })} />
        );
      }}</QueryState>
    </>
  );
}

export function TraceDetailPage() {
  const { t } = useI18n();
  const { taskId = "" } = useParams();
  const trace = useTrace(taskId);
  const [selected, setSelected] = useState<Span | null>(null);
  return (
    <QueryState query={trace}>{(tr) => {
      const failedSpans = tr.spans.filter((s) => s.status === "error" || (s.http_status ?? 0) >= 500 || (s.exceptions ?? []).length > 0).length;
      const current = selected ?? tr.spans.find((s) => (s.exceptions ?? []).length > 0) ?? null;
      return (
        <>
          <PageTitle kicker={<><Link to="/traces">{t("traces.title")}</Link> / {taskId}</>} title={t("traces.detailTitle")}
            subtitle={<span className="font-mono text-xs">trace {tr.trace_id} · {t("traces.spanSummary", { n: tr.spans.length, f: failedSpans })}</span>} />
          <div className="grid gap-7 xl:grid-cols-3">
            <Card index="01" title={t("traces.waterfall")} className="xl:col-span-2" actions={<span className="font-mono text-xs">{t("traces.selectSpan")}</span>}>
              <TraceWaterfall spans={tr.spans} onSelect={setSelected} selectedId={current?.span_id ?? null} />
            </Card>
            <Card index="02" title={t("traces.span")}>
              {current ? (
                <div className="space-y-3">
                  <KeyValue rows={[
                    [t("traces.service"), current.service ?? "—"], [t("traces.name"), current.name], [t("traces.kind"), current.kind ?? "—"],
                    [t("traces.duration"), ms(current.duration_ms)], [t("traces.httpStatus"), current.http_status ?? "—"],
                    [t("traces.tool"), current.tool_name ?? "—"], [t("traces.errorClass"), current.error_class ?? "—"],
                    [t("traces.source"), <SourceTag key="s" sourceType={current.source_type} />],
                  ]} />
                  {(current.exceptions ?? []).map((ex, i) => {
                    const frames = ((ex.frames as { file: string; line: number; function: string }[]) ?? []).slice(-8);
                    return (
                      <div key={i} className="border-2 border-accent p-2.5">
                        <div className="font-semibold">✕ {String(ex.type)}</div>
                        <div className="text-xs text-muted">{String(ex.message ?? "")}</div>
                        <div className="mt-2 font-mono text-[11px] uppercase text-muted">{t("traces.stack")}</div>
                        <ol className="mt-1 space-y-0.5 font-mono text-[11px]">
                          {frames.map((f, j) => (
                            <li key={j} className={`break-all px-1 ${j === frames.length - 1 ? "bg-accent text-accent-ink" : ""}`}>{f.file}:{f.line} · {f.function}</li>
                          ))}
                        </ol>
                      </div>
                    );
                  })}
                </div>
              ) : <p className="text-sm text-muted">{t("traces.selectSpan")}</p>}
            </Card>
            <Card index="03" title={t("traces.related")} className="xl:col-span-3">
              <Table head={[t("traces.colTime"), t("traces.colType"), t("traces.service"), t("traces.colSeverity"), t("traces.source")]} rows={tr.events.map((e, i) => [
                <span key={`ti${i}`} className="font-mono text-xs">{timestamp(String(e.occurred_at))}</span>, <Mono key={`t${i}`}>{String(e.type)}</Mono>, String(e.service ?? "—"),
                <StatusBadge key={`s${i}`} status={String(e.severity) === "error" ? "failed" : String(e.severity)} label={String(e.severity)} />,
                <SourceTag key={`src${i}`} sourceType={String(e.source_type)} />,
              ])} empty={<EmptyState title={t("traces.noRelated")} />} />
            </Card>
          </div>
        </>
      );
    }}</QueryState>
  );
}
