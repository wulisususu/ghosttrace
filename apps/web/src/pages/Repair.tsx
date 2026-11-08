import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  useAction, usePatch, usePatchApprovals, usePatchVerifications, usePatches, useReproductions, useVerification,
  useVerifications, type Accepted, type Verification,
} from "../api/hooks";
import { DiffViewer } from "../components/DiffViewer";
import { JobStatus } from "../components/JobStatus";
import { PageTitle, hasRole, useRoles } from "../components/Layout";
import {
  Badge, Card, ConfirmButton, EmptyState, JsonBlock, KeyValue, Mono, QueryState, SourceTag, StatusBadge, Table,
} from "../components/ui";
import { useI18n } from "../i18n";
import { ms, shortId, timestamp } from "../lib/format";

function riskTone(level: string) {
  return level === "none" ? "done" : level === "blocked" || level === "critical" || level === "high" ? "hot" : "progress";
}

export function ReproductionsPage() {
  const { t } = useI18n();
  const repros = useReproductions();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <PageTitle kicker={t("repro.kicker")} title={t("repro.title")} subtitle={t("repro.subtitle")} />
      <QueryState query={repros} empty={(r) => r.length ? null : <EmptyState title={t("repro.empty")} />}>{(list) => (
        <>
          <Table minWidth={860} head={[t("incidents.colReproduction"), t("repro.colIncident"), t("incidents.colResult"), t("incidents.colExecution"), t("incidents.colRuns"), t("incidents.colCommit"), t("repro.colManifest"), t("incidents.colCreated")]} rows={list.map((r) => [
            <button key="o" type="button" aria-expanded={open === r.id} className="font-mono text-xs font-semibold underline" onClick={() => setOpen(open === r.id ? null : r.id)}>{shortId(r.id)}</button>,
            <Link key="i" className="font-mono text-xs" to={`/incidents/${r.incident_id}`}>{shortId(r.incident_id)}</Link>,
            <StatusBadge key="r" status={r.result} />, <SourceTag key="e" sourceType={r.mode} executionMode={r.execution_mode} />,
            r.runs.length, <Mono key="c">{shortId(r.source_commit, 10)}</Mono>, <Mono key="m">{r.manifest_digest.slice(7, 19)}</Mono>,
            <span key="t" className="font-mono text-xs">{timestamp(String(r.created_at))}</span>,
          ])} />
          {open && list.filter((r) => r.id === open).map((r) => (
            <div key={r.id} className="grid gap-7 lg:grid-cols-2">
              <Card index="01" title={t("repro.manifest")}><JsonBlock value={r.manifest} /></Card>
              <Card index="02" title={t("repro.runs")}>
                <ol className="mb-3 list-decimal space-y-1 pl-5 text-xs">{r.steps.map((s) => <li key={s}>{s}</li>)}</ol>
                <JobStatus jobId={r.job_id ?? null} />
                <div className="mt-2"><JsonBlock value={r.runs} /></div>
              </Card>
            </div>
          ))}
        </>
      )}</QueryState>
    </>
  );
}

export function PatchesPage() {
  const { t, status } = useI18n();
  const patches = usePatches();
  return (
    <>
      <PageTitle kicker={t("patches.kicker")} title={t("patches.title")} subtitle={t("patches.subtitle")} />
      <QueryState query={patches} empty={(p) => p.length ? null : <EmptyState title={t("patches.empty")} />}>{(list) => (
        <Table minWidth={860} head={[t("incidents.colPatch"), t("incidents.colStatus"), t("incidents.colRisk"), t("incidents.colFiles"), t("patches.colChanges"), t("incidents.colGeneratedBy"), t("patches.colBaseline"), t("incidents.colCreated")]} rows={list.map((p) => [
          <Link key="p" className="font-cond text-lg font-extrabold no-underline hover:underline" to={`/patches/${p.id}`}>v{p.version} · {shortId(p.id)}</Link>,
          <StatusBadge key="s" status={p.status} />, <Badge key="r" tone={riskTone(p.risk_level)} icon="">{p.risk_level}</Badge>,
          <span key="f" className="break-all font-mono text-xs">{p.files.join(", ") || "—"}</span>,
          <span key="c" className="font-mono text-xs">{`+${String(p.stats.additions ?? 0)} −${String(p.stats.deletions ?? 0)}`}</span>,
          status(String(p.model_provenance.generated_by ?? "")), <Mono key="b">{shortId(p.source_commit, 10)}</Mono>,
          <span key="t" className="font-mono text-xs">{timestamp(String(p.created_at))}</span>,
        ])} />
      )}</QueryState>
    </>
  );
}

export function PatchReviewPage() {
  const { t, status } = useI18n();
  const { id = "" } = useParams();
  const patch = usePatch(id);
  const approvals = usePatchApprovals(id);
  const verifications = usePatchVerifications(id);
  const roles = useRoles();
  const [job, setJob] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const verify = useAction<Record<string, never>, Accepted>(`/api/v1/patches/${id}/verifications`, [["patch-verifications", id], ["patch", id]]);
  const decide = useAction<Record<string, unknown>, unknown>(`/api/v1/patches/${id}/approvals`, [["patch-approvals", id], ["patch", id]]);
  const apply = useAction<Record<string, never>, Accepted>(`/api/v1/patches/${id}/apply-to-lab`, [["patch", id], ["patch-approvals", id]]);
  const reject = useAction<Record<string, unknown>, unknown>(`/api/v1/patches/${id}/reject`, [["patch", id]]);
  return (
    <QueryState query={patch}>{(p) => {
      const latest = verifications.data?.[0];
      const violations = (p.risk.violations as string[] | undefined) ?? [];
      const findings = (p.risk.introduced_findings as Record<string, unknown>[] | undefined) ?? [];
      return (
        <>
          <PageTitle
            kicker={<><Link to="/patches">{t("patches.title")}</Link> / <Link to={`/incidents/${p.incident_id}`}>{t("patches.incident", { id: shortId(p.incident_id) })}</Link></>}
            title={p.rationale ? <>{t("patches.reviewTitle", { version: p.version })} <span className="block font-cond text-2xl font-extrabold sm:text-3xl">{p.rationale}</span></> : t("patches.reviewTitle", { version: p.version })}
            subtitle={<span className="font-mono text-xs">{p.files.join(", ")} · +{String(p.stats.additions ?? 0)} −{String(p.stats.deletions ?? 0)} · {t("patches.baseline")} {shortId(p.source_commit, 10)} · {p.diff_digest.slice(0, 19)}…</span>}
            actions={<>
              <StatusBadge status={p.status} />
              {hasRole(roles, "operator") && ["proposed", "failed"].includes(p.status) && (
                <ConfirmButton label={t("patches.reject")} variant="danger" onConfirm={() => reject.mutateAsync({ reason: t("patches.rejectReason"), expected_version: p.row_version })} />
              )}
              {hasRole(roles, "operator") && p.status === "proposed" && (
                <ConfirmButton label={t("patches.verify")} description={t("patches.verifyHint")}
                  onConfirm={async () => setJob((await verify.mutateAsync({})).job_id)} />
              )}
            </>} />
          {job && <JobStatus jobId={job} />}
          {violations.length > 0 && (
            <Card variant="signal" title={t("patches.blocked")}><ul className="list-disc space-y-1 pl-5 text-sm">{violations.map((v) => <li key={v}>{v}</li>)}</ul></Card>
          )}
          <div className="grid gap-7 xl:grid-cols-12">
            <div className="flex min-w-0 flex-col gap-7 xl:col-span-8">
              <Card index="01" title={t("patches.diff")}><DiffViewer diff={p.diff_text} /></Card>
              <Card index="02" title={t("patches.verification")} actions={latest ? <SourceTag executionMode={latest.execution_mode} /> : null}>
                {latest ? <VerificationSummary v={latest} /> : <EmptyState title={t("patches.notVerified")} />}
              </Card>
            </div>
            <div className="flex min-w-0 flex-col gap-7 xl:col-span-4">
              <Card index="03" title={t("patches.risk")}>
                <KeyValue rows={[[t("patches.level"), <Badge key="l" tone={riskTone(p.risk_level)} icon="">{p.risk_level}</Badge>],
                  [t("patches.introduced"), findings.length], [t("patches.preexisting"), String(p.risk.preexisting_findings ?? 0)],
                  [t("patches.digest"), <Mono key="d">{p.diff_digest.slice(0, 23)}…</Mono>]]} />
                {findings.length > 0 && <div className="mt-2"><JsonBlock value={findings} /></div>}
              </Card>
              <Card index="04" title={t("patches.provenance")}>
                <KeyValue rows={[[t("patches.generatedBy"), status(String(p.model_provenance.generated_by ?? ""))], [t("patches.prompt"), p.prompt_version],
                  [t("patches.rationale"), p.rationale ?? "—"], [t("patches.attempts"), String(((p.model_provenance.attempts as unknown[]) ?? []).length || 1)]]} />
              </Card>
              <Card variant="ink">
                <div className="font-mono text-xs uppercase opacity-70">05 · {t("patches.approval")}</div>
                <p className="mt-2 text-[13px] opacity-90">{t("patches.rules")}</p>
                {hasRole(roles, "approver") && p.status === "proposed" && (
                  <div className="mt-3 flex flex-col gap-2">
                    <label className="flex flex-col gap-1 text-sm">
                      <span className="font-mono text-xs uppercase opacity-70">{t("patches.comment")}</span>
                      <input value={comment} onChange={(e) => setComment(e.target.value)} className="field-input" />
                    </label>
                    <div className="flex flex-wrap gap-2">
                      <ConfirmButton label={t("patches.approve")} disabled={!latest?.verified}
                        description={t("patches.approveHint", { digest: p.diff_digest.slice(7, 15), version: p.version })}
                        onConfirm={() => decide.mutateAsync({ decision: "approved", comment, patch_digest: p.diff_digest, patch_version: p.version })} />
                      <ConfirmButton label={t("patches.reject")} variant="danger"
                        onConfirm={() => decide.mutateAsync({ decision: "rejected", comment, patch_digest: p.diff_digest, patch_version: p.version })} />
                    </div>
                    {!latest?.verified && <p className="text-xs font-semibold text-accent">{t("patches.needsVerified")}</p>}
                  </div>
                )}
                {hasRole(roles, "approver") && p.status === "approved_for_lab" && (
                  <div className="mt-3"><ConfirmButton label={t("patches.apply")} description={t("patches.applyHint")}
                    onConfirm={async () => setJob((await apply.mutateAsync({})).job_id)} /></div>
                )}
                <div className="mt-4">
                  <QueryState query={approvals} empty={(a) => a.length ? null : <p className="text-sm opacity-80">{t("patches.noDecisions")}</p>}>{(list) => (
                    <ul className="flex flex-col">
                      {list.map((a) => (
                        <li key={a.id} className="flex flex-wrap items-center gap-2 border-b border-hair py-2 font-mono text-xs">
                          <span className="font-semibold">{a.decision}</span> · {a.status} · {a.actor_id} · {timestamp(a.expires_at)} · {shortId(a.baseline_sha, 10)}
                        </li>
                      ))}
                    </ul>
                  )}</QueryState>
                </div>
                <p className="mt-3 font-mono text-[11px] opacity-60">{t("patches.serverDecides")}</p>
              </Card>
            </div>
          </div>
        </>
      );
    }}</QueryState>
  );
}

function verdict(report: Record<string, unknown>): string {
  const passed = Number(report.passed ?? 0);
  const failed = Number(report.failed ?? 0) + Number(report.errors ?? 0);
  if (failed > 0) return `FAIL ${failed}`;
  return `PASS ${passed}`;
}

function TestColumn({ title, report, last }: { title: string; report: Record<string, unknown>; last?: boolean }) {
  const { t } = useI18n();
  const ran = report && Object.keys(report).length > 0;
  return (
    <div className={`min-w-0 py-3 pr-4 ${last ? "" : "sm:border-r sm:border-line"} sm:pl-4 sm:first:pl-0`}>
      <div className="font-mono text-xs uppercase">{title}</div>
      {!ran ? <div className="mt-1 font-wide text-2xl font-black text-muted">{t("common.notRun")}</div> : (
        <>
          <div className="font-wide text-3xl font-black leading-tight tabular">{verdict(report)}</div>
          <dl className="mt-1 space-y-1 text-xs">
            {([[t("verification.exitCode"), String(report.exit_code)],
              [t("verification.counts"), `${String(report.passed)} / ${String(report.failed)} / ${String(report.errors)}`],
              [t("verification.duration"), ms(report.duration_ms as number)],
              [t("verification.selection"), ((report.selection as string[]) ?? []).join(", ") || "—"]] as const).map(([k, v]) => (
              <div key={k}><dt className="font-mono uppercase text-muted">{k}</dt><dd className="break-all font-mono">{v}</dd></div>
            ))}
          </dl>
          {report.log_excerpt ? <details className="mt-1 text-xs"><summary className="cursor-pointer font-mono uppercase">{t("verification.log")}</summary><pre className="max-h-48 overflow-auto whitespace-pre-wrap bg-sunken p-2">{String(report.log_excerpt)}</pre></details> : null}
        </>
      )}
    </div>
  );
}

export function VerificationSummary({ v }: { v: Verification }) {
  const { t } = useI18n();
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={v.result} /> <SourceTag executionMode={v.execution_mode} />
        <Badge tone={v.verified ? "done" : "off"}>{v.verified ? t("verification.verified") : t("verification.notVerified")}</Badge>
        <Link className="ml-auto text-sm font-semibold" to={`/verifications/${v.id}`}>{t("verification.details")} →</Link>
      </div>
      <div className="grid border-b border-line sm:grid-cols-3">
        <TestColumn title={t("verification.before")} report={v.before} />
        <TestColumn title={t("verification.after")} report={v.after} />
        <TestColumn title={t("verification.regression")} report={v.regressions} last />
      </div>
      {v.execution_mode === "simulated" && <div className="border-2 border-dashed border-fg p-3 text-sm">{t("verification.simulatedNote")}</div>}
      {v.reasons.length > 0 && <ul className="list-disc pl-5 text-xs">{v.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
    </div>
  );
}

export function VerificationsPage() {
  const { t } = useI18n();
  const list = useVerifications();
  return (
    <>
      <PageTitle kicker={t("verification.kicker")} title={t("verification.title")} subtitle={t("verification.subtitle")} />
      <QueryState query={list} empty={(v) => v.length ? null : <EmptyState title={t("verification.empty")} />}>{(items) => (
        <Table head={[t("verification.colVerification"), t("incidents.colPatch"), t("incidents.colResult"), t("incidents.colExecution"), t("verification.colVerified"), t("verification.colEnded")]} rows={items.map((v) => [
          <Link key="v" className="font-mono text-xs font-semibold" to={`/verifications/${v.id}`}>{shortId(v.id)}</Link>,
          <Link key="p" className="font-mono text-xs" to={`/patches/${v.patch_id}`}>{shortId(v.patch_id)}</Link>,
          <StatusBadge key="r" status={v.result} />, <SourceTag key="e" executionMode={v.execution_mode} />,
          <Badge key="x" tone={v.verified ? "done" : "off"}>{v.verified ? t("common.yes") : t("common.no")}</Badge>,
          <span key="t" className="font-mono text-xs">{timestamp(String(v.ended_at ?? ""))}</span>,
        ])} />
      )}</QueryState>
    </>
  );
}

export function VerificationDetailPage() {
  const { t } = useI18n();
  const { id = "" } = useParams();
  const v = useVerification(id);
  return (
    <QueryState query={v}>{(item) => (
      <>
        <PageTitle kicker={<Link to={`/patches/${item.patch_id}`}>← {t("verification.backToPatch")}</Link>} title={t("verification.detailTitle")}
          subtitle={<span className="font-mono text-xs">{item.id}</span>} />
        <Card index="01" title={t("verification.tracks")}><VerificationSummary v={item} /></Card>
        <div className="grid gap-7 lg:grid-cols-2">
          <Card index="02" title={t("verification.environment")}><JsonBlock value={item.report.environment ?? {}} /></Card>
          <Card index="03" title={t("verification.facts")}><JsonBlock value={{ facts: item.report.facts, replays: item.report.replays }} /></Card>
        </div>
        <JobStatus jobId={item.job_id ?? null} />
      </>
    )}</QueryState>
  );
}
