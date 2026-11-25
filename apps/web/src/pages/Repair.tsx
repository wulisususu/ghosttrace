import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  useAction, useIncidentPatches, useOverview, usePatch, usePatchApprovals, usePatchVerifications, usePatches, useReproductions,
  useVerification,
  useVerifications, type Accepted, type Patch, type Verification,
} from "../api/hooks";
import { DiffViewer } from "../components/DiffViewer";
import { JobStatus } from "../components/JobStatus";
import { PageTitle, hasRole, useRoles } from "../components/Layout";
import {
  AutoKV, Badge, Card, ConfirmButton, Digest, EmptyState, JsonBlock, KeyValue, Mono, QueryState, SourceTag, StatusBadge, Table,
} from "../components/ui";
import { type I18n, useI18n } from "../i18n";
import { ms, shortId, timestamp } from "../lib/format";


type DiagnosisBasis = { source?: string; hypothesis_id?: string | null; frame_role?: string | null };
type Translate = I18n["t"];

/** Which diagnosis the patch was generated from (rules, or a causally validated LLM hypothesis). */
export function basisLabel(basis: DiagnosisBasis | undefined, t: Translate): string {
  if (!basis?.source) return t("patches.basisNone");
  if (basis.source === "llm") {
    const role = basis.frame_role === "direct caller" ? t("patches.roleCaller") : t("patches.roleRaising");
    return t("patches.basisLlm", { id: basis.hypothesis_id ?? "?", role });
  }
  return t("patches.basisRules", { id: basis.hypothesis_id ?? "—" });
}

type BaselineState = {
  baseline: string; lab_head: string | null; current: boolean; error?: string;
  experiment: { id: string; scenario_id: string; status: string; deadline: string; restore_reason: string | null } | null;
};

const AWAITING = ["proposed", "approved_for_lab"];

/** Spec console-approval-clarity R11: is the lab still running the commit this patch was verified against? Read from
 *  the server's `baseline_state` (lab HEAD + the Fault Lab experiment that injected the baseline). */
export function baselineStale(p: Patch): boolean {
  const state = p.baseline_state as BaselineState | null | undefined;
  return AWAITING.includes(p.status) && state != null && !state.current;
}

export function BaselineNotice({ p, link = false }: { p: Patch; link?: boolean }) {
  const { t, status } = useI18n();
  const state = p.baseline_state as BaselineState | null | undefined;
  if (!state || !AWAITING.includes(p.status)) return null;
  const exp = state.experiment;
  if (state.current) {
    if (exp?.status !== "running") return null;
    return (
      <p data-testid="baseline-deadline" className="border-2 border-line px-3 py-2 text-sm">
        {t("patches.baselineRunning", { scenario: exp.scenario_id, deadline: timestamp(exp.deadline) })}
      </p>
    );
  }
  return (
    <div data-testid="baseline-stale">
      <Card variant="signal" title={t("patches.baselineStaleTitle")}>
        <ul className="flex flex-col gap-1 text-sm">
          {exp && <li>{t("patches.baselineExperiment", { id: shortId(exp.id), status: status(exp.status),
            reason: exp.restore_reason ?? "—", deadline: timestamp(exp.deadline) })}</li>}
          <li className="font-mono text-xs">{t("patches.baselineHeads", { head: state.lab_head ? shortId(state.lab_head, 10) : t("patches.baselineUnreadable"),
            baseline: shortId(state.baseline, 10) })}</li>
          {state.error && <li className="font-mono text-xs">{state.error}</li>}
          <li className="font-semibold">{t("patches.baselineAction")}</li>
          {link && <li><Link to={`/patches/${p.id}`}>{t("patches.reviewTitle", { version: p.version })} →</Link></li>}
        </ul>
      </Card>
    </div>
  );
}

type FeedbackRef = { patch_id: string; version: number; verification_id: string; result: string };

const feedbackOf = (p: Patch): FeedbackRef[] =>
  ((p.model_provenance.verification_feedback as FeedbackRef[] | undefined) ?? []).filter((f) => f && f.patch_id);

function FedBack({ f }: { f: FeedbackRef }) {
  const { t } = useI18n();
  const v = useVerification(f.verification_id);
  return (
    <li data-testid="feedback-used" className="flex flex-col gap-1 border-b border-hair py-2 text-sm">
      <span className="flex flex-wrap items-center gap-2">
        <Link className="font-semibold" to={`/patches/${f.patch_id}`}>{t("patches.reviewTitle", { version: f.version })}</Link>
        <StatusBadge status={v.data?.result ?? f.result} />
        {v.data && <SourceTag executionMode={v.data.execution_mode} />}
        <Link className="ml-auto font-mono text-xs" to={`/verifications/${f.verification_id}`}>{t("patches.feedbackVerification", { id: shortId(f.verification_id) })} →</Link>
      </span>
      {(v.data?.reasons.length ?? 0) > 0 && <ul className="list-disc pl-5 text-xs">{v.data?.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
    </li>
  );
}

/** Spec console-approval-clarity R10: the real failed verifications this patch was written from, and the later
 *  patch that read this one's failure. Both come from recorded `model_provenance.verification_feedback`. */
export function FeedbackChain({ p }: { p: Patch }) {
  const { t } = useI18n();
  const siblings = useIncidentPatches(p.incident_id);
  const used = feedbackOf(p);
  const readBy = (siblings.data ?? []).filter((o) => o.id !== p.id && feedbackOf(o).some((f) => f.patch_id === p.id));
  if (!used.length && !readBy.length) return null;
  return (
    <div data-testid="feedback-chain">
      <Card variant="boxed" title={used.length ? t("patches.feedbackUsedTitle") : t("patches.feedbackReadByTitle")}>
        {used.length > 0 && (
          <>
            <p className="text-sm">{t("patches.feedbackUsed", { version: p.version })}</p>
            <ul className="flex flex-col">{used.map((f) => <FedBack key={f.verification_id} f={f} />)}</ul>
          </>
        )}
        {readBy.map((o) => (
          <p key={o.id} data-testid="feedback-read-by" className="mt-2 text-sm">
            {t("patches.feedbackReadBy")} <Link className="font-semibold" to={`/patches/${o.id}`}>{t("patches.reviewTitle", { version: o.version })}</Link>
            {" "}<StatusBadge status={o.status} />
          </p>
        ))}
        <p className="mt-2 font-mono text-[11px] opacity-70">{t("patches.feedbackHint")}</p>
      </Card>
    </div>
  );
}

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
          {open && list.filter((r) => r.id === open).map((r) => {
            const { steps: _steps, ...manifest } = r.manifest as Record<string, unknown>;
            return (
              <div key={r.id} className="grid gap-7 lg:grid-cols-12">
                <Card index="01" title={t("repro.manifest")} className="lg:col-span-5" actions={<Mono>{r.manifest_digest.slice(0, 19)}…</Mono>}>
                  <AutoKV value={{ source_commit: r.source_commit, ...manifest }} />
                </Card>
                <Card index="02" title={t("repro.runs")} className="lg:col-span-7" actions={<SourceTag executionMode={r.execution_mode} />}>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {(r.runs as Record<string, unknown>[]).map((run, i) => (
                      <div key={i} className={`min-w-0 border-2 p-3 ${r.execution_mode === "real" ? "border-line" : "border-dashed border-line"}`}>
                        <div className="font-mono text-xs uppercase">{t("repro.run", { n: Number(run.run_index ?? i) + 1 })}</div>
                        <div className="font-wide text-2xl font-black leading-tight">{String(run.http_status ?? run.exit_code ?? "—")}</div>
                        <div className="break-all font-mono text-xs">{String(run.exception_type ?? "")} {run.top_frame_function ? `· ${String(run.top_frame_function)}` : ""}</div>
                        <div className="font-mono text-xs text-muted">{ms(run.duration_ms as number)}</div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 font-mono text-xs uppercase">{t("repro.steps")}</div>
                  <ol className="mt-1 list-decimal space-y-1 pl-5 text-xs">{r.steps.map((s) => <li key={s}>{s}</li>)}</ol>
                  <div className="mt-3"><JobStatus jobId={r.job_id ?? null} /></div>
                </Card>
              </div>
            );
          })}
        </>
      )}</QueryState>
    </>
  );
}

function Gates({ p }: { p: Patch }) {
  const { t } = useI18n();
  const violations = ((p.risk.violations as string[] | undefined) ?? []).length;
  const gates: [string, boolean][] = [
    [t("patches.gateDiff"), violations === 0],
    [t("patches.gateRisk"), !["high", "critical", "blocked"].includes(p.risk_level)],
  ];
  return (
    <span className="inline-flex gap-1">
      {gates.map(([name, ok]) => (
        <span key={name} title={`${name}: ${ok ? t("patches.gatePassed") : t("patches.gateFailed")}`} aria-label={`${name}: ${ok ? t("patches.gatePassed") : t("patches.gateFailed")}`}
          className={`inline-block h-3 w-3 ${ok ? "bg-fg" : "bg-accent"}`} />
      ))}
    </span>
  );
}

export function PatchesPage() {
  const { t, status } = useI18n();
  const patches = usePatches();
  return (
    <>
      <PageTitle kicker={t("patches.kicker")} title={t("patches.title")} subtitle={t("patches.subtitle")} />
      <QueryState query={patches} empty={(p) => p.length ? null : <EmptyState title={t("patches.empty")} />}>{(list) => (
        <Table minWidth={960} head={[t("incidents.colPatch"), t("incidents.colStatus"), t("patches.colGates"), t("incidents.colRisk"), t("incidents.colFiles"), t("patches.colChanges"), t("incidents.colGeneratedBy"), t("patches.colBaseline"), t("incidents.colCreated")]} rows={list.map((p) => [
          <div key="p"><Link className="font-cond text-lg font-extrabold no-underline hover:underline" to={`/patches/${p.id}`}>v{p.version} · {shortId(p.id)}</Link>{p.rationale ? <div className="text-xs">{p.rationale}</div> : null}</div>,
          <StatusBadge key="s" status={p.status} />, <Gates key="g" p={p} />, <Badge key="r" tone={riskTone(p.risk_level)} icon="">{status(p.risk_level)}</Badge>,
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
      const stale = baselineStale(p);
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
          <BaselineNotice p={p} />
          <FeedbackChain p={p} />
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
                  [t("patches.digest"), <Digest key="d" value={p.diff_digest} />]]} />
                {findings.length > 0 && <div className="mt-2"><JsonBlock value={findings} /></div>}
              </Card>
              <Card index="04" title={t("patches.provenance")}>
                <KeyValue rows={[[t("patches.generatedBy"), status(String(p.model_provenance.generated_by ?? ""))],
                  [t("patches.basis"), basisLabel(p.model_provenance.diagnosis_basis as DiagnosisBasis | undefined, t)],
                  [t("patches.prompt"), p.prompt_version],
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
                      <ConfirmButton label={t("patches.approve")} disabled={!latest?.verified || stale}
                        description={<span className="flex flex-col gap-1">{t("patches.approveHint", { version: p.version })}
                          <Digest value={p.diff_digest} copy={false} />{t("patches.approveExpiry")}</span>}
                        onConfirm={() => decide.mutateAsync({ decision: "approved", comment, patch_digest: p.diff_digest, patch_version: p.version })} />
                      <ConfirmButton label={t("patches.reject")} variant="danger"
                        onConfirm={() => decide.mutateAsync({ decision: "rejected", comment, patch_digest: p.diff_digest, patch_version: p.version })} />
                    </div>
                    {!latest?.verified && <p className="text-xs font-semibold text-accent">{t("patches.needsVerified")}</p>}
                    {stale && <p data-testid="approve-disabled-baseline" className="text-xs font-semibold text-accent">{t("patches.baselineDisabled")}</p>}
                  </div>
                )}
                {hasRole(roles, "approver") && p.status === "approved_for_lab" && (
                  <div className="mt-3"><ConfirmButton label={t("patches.apply")} description={t("patches.applyHint")} disabled={stale}
                    onConfirm={async () => setJob((await apply.mutateAsync({})).job_id)} /></div>
                )}
                <div className="mt-4">
                  <QueryState query={approvals} empty={(a) => a.length ? null : <p className="text-sm opacity-80">{t("patches.noDecisions")}</p>}>{(list) => (
                    <ul className="flex flex-col">
                      {list.map((a) => (
                        <li key={a.id} data-testid="approval-row" className="flex flex-col gap-1 border-b border-hair py-2 font-mono text-xs">
                          <span><span className="font-semibold">{a.decision}</span> · {a.status} · {a.actor_id} · {t("patches.baseline")} {shortId(a.baseline_sha, 10)}</span>
                          <span>{t("patches.decidedAt")} {timestamp(a.created_at)}</span>
                          <span className="opacity-80">{t("patches.expiresAt")} {timestamp(a.expires_at)}</span>
                          {a.consumed_at && <span>{t("patches.consumedAt")} {timestamp(a.consumed_at)}</span>}
                          <span className="flex flex-wrap items-center gap-1">{t("patches.boundDigest")} <Digest value={a.patch_digest} copy={false} /></span>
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

function trackState(report: Record<string, unknown>): "met" | "unmet" | "none" {
  if (!report || Object.keys(report).length === 0) return "none";
  return Number(report.failed ?? 0) + Number(report.errors ?? 0) === 0 && Number(report.exit_code ?? 0) === 0 ? "met" : "unmet";
}

function Tracks({ v }: { v: Verification }) {
  const cells: [string, Record<string, unknown>][] = [["A", v.before], ["B", v.after], ["C", v.regressions]];
  return (
    <span className="inline-flex gap-0.5">
      {cells.map(([name, report]) => {
        const state = trackState(report);
        return <span key={name} title={`${name}: ${state}`} className={`inline-grid h-[22px] w-[22px] place-items-center font-mono text-[11px] ${state === "met" ? "bg-fg text-bg" : state === "unmet" ? "bg-accent text-accent-ink" : "border-[1.5px] border-hair text-muted"}`}>{name}</span>;
      })}
    </span>
  );
}

export function VerificationsPage() {
  const { t } = useI18n();
  const list = useVerifications();
  const overview = useOverview();
  const failed = (list.data ?? []).filter((v) => ["FAILED", "failed"].includes(v.result)).length;
  return (
    <>
      <div className="grid gap-6 lg:grid-cols-12 lg:items-end">
        <div className="min-w-0 lg:col-span-7">
          <div className="mb-1 font-mono text-xs uppercase">{t("verification.kicker")}</div>
          <h1 className="font-wide text-[34px] font-black leading-[1.02] tracking-tight sm:text-5xl">{t("verification.title")}</h1>
          <p className="mt-2 text-sm">{t("verification.subtitle")}</p>
        </div>
        <div className="grid grid-cols-3 border-t-[3px] border-line lg:col-span-5">
          {([[t("verification.sumReal"), overview.data?.verified_fixes ?? 0], [t("verification.sumSim"), overview.data?.simulated_verifications ?? 0], [t("verification.sumFailed"), failed]] as [string, number][]).map(([label, n]) => (
            <div key={label} className="pr-2 pt-2.5"><div className="font-mono text-xs uppercase">{label}</div><div className={`font-wide text-4xl font-black leading-tight tabular ${n === 0 ? "text-muted" : ""}`}>{n}</div></div>
          ))}
        </div>
      </div>
      <QueryState query={list} empty={(v) => v.length ? null : <EmptyState title={t("verification.empty")} />}>{(items) => (
        <>
          <Table head={[t("verification.colVerification"), t("incidents.colPatch"), "A · B · C", t("incidents.colResult"), t("incidents.colExecution"), t("verification.colVerified"), t("verification.colEnded")]} rows={items.map((v) => [
            <Link key="v" className="font-mono text-xs font-semibold" to={`/verifications/${v.id}`}>{shortId(v.id)}</Link>,
            <Link key="p" className="font-mono text-xs" to={`/patches/${v.patch_id}`}>{shortId(v.patch_id)}</Link>,
            <Tracks key="abc" v={v} />,
            <StatusBadge key="r" status={v.result} />, <SourceTag key="e" executionMode={v.execution_mode} />,
            <Badge key="x" tone={v.verified ? "done" : "off"}>{v.verified ? t("common.yes") : t("common.no")}</Badge>,
            <span key="t" className="font-mono text-xs">{timestamp(String(v.ended_at ?? ""))}</span>,
          ])} />
          <p className="font-mono text-xs text-muted">{t("verification.legend")}</p>
        </>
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
          <Card index="02" title={t("verification.environment")}><AutoKV value={(item.report.environment ?? {}) as Record<string, unknown>} /></Card>
          <Card index="03" title={t("verification.facts")}>
            <AutoKV value={{ ...((item.report.facts ?? {}) as Record<string, unknown>), replays: item.report.replays }} />
            <details className="mt-3 font-mono text-xs"><summary className="cursor-pointer uppercase">JSON</summary><JsonBlock value={{ facts: item.report.facts, replays: item.report.replays }} /></details>
          </Card>
        </div>
        <JobStatus jobId={item.job_id ?? null} />
      </>
    )}</QueryState>
  );
}
