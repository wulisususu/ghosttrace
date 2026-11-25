import { Link } from "react-router-dom";
import { useAction, useReconcilePlan, type ReconcilePlan } from "../api/hooks";
import { hasRole, useRoles } from "./Layout";
import { Card, ConfirmButton, EmptyState, Mono, QueryState, StatusBadge, Table } from "./ui";
import { useI18n } from "../i18n";
import { shortId, timestamp } from "../lib/format";

/** Read-only plan for operators; only a person with the admin role can apply exactly the plan shown. */
export function ReconcileCard() {
  const { t } = useI18n();
  const roles = useRoles();
  const canRead = hasRole(roles, "operator");
  const plan = useReconcilePlan(canRead);
  const apply = useAction<{ plan_digest: string }, unknown>("/api/v1/reconciliation/incidents:apply", [["reconcile-plan"], ["incidents"]]);
  if (!canRead) return null;
  return (
    <Card index="06" title={t("reconcile.title")} actions={<span className="font-mono text-xs">{t("reconcile.hint")}</span>}>
      <QueryState query={plan}>{(p: ReconcilePlan) => {
        const actionable = p.incidents.filter((i) => i.action);
        return (
          <div className="flex flex-col gap-3">
            <p className="text-sm">{t("reconcile.explain")}</p>
            <div className="font-mono text-xs">
              {t("reconcile.counts", { r: p.counts.resolved, c: p.counts.cancelled, s: p.counts.skipped, p: p.counts.patches_to_proposed })}
              {" · "}{t("reconcile.generated", { at: timestamp(p.generated_at) })}
            </div>
            <div className="break-all font-mono text-xs">{t("reconcile.digest")} <Mono>{p.plan_digest}</Mono></div>
            {p.incidents.length === 0 && p.patches.length === 0 ? <EmptyState title={t("reconcile.empty")} /> : (
              <Table minWidth={760} head={[t("reconcile.colIncident"), t("reconcile.colFrom"), t("reconcile.colClass"), t("reconcile.colAction"), t("reconcile.colReason")]}
                rows={p.incidents.map((i) => [
                  <Link key="i" to={`/incidents/${i.incident_id}`} className="font-mono text-xs">{shortId(i.incident_id)}</Link>,
                  <StatusBadge key="f" status={i.workflow_status} />,
                  i.klass,
                  i.action ? <StatusBadge key="a" status={i.action} /> : t("reconcile.skip"),
                  <span key="r" className="text-xs">{i.reason}</span>,
                ])} />
            )}
            {p.patches.length > 0 && (
              <Table minWidth={520} head={[t("reconcile.colPatch"), t("reconcile.colIncident"), t("reconcile.colAction"), t("reconcile.colApprovals")]}
                rows={p.patches.map((x) => [
                  <Link key="p" to={`/patches/${x.patch_id}`} className="font-mono text-xs">{shortId(x.patch_id)} v{x.version}</Link>,
                  <Link key="i" to={`/incidents/${x.incident_id}`} className="font-mono text-xs">{shortId(x.incident_id)}</Link>,
                  t("reconcile.toProposed"),
                  x.approvals.map((a) => a.status).join(", "),
                ])} />
            )}
            {hasRole(roles, "admin") && (actionable.length > 0 || p.patches.length > 0) && (
              <ConfirmButton label={t("reconcile.apply")} variant="danger"
                description={t("reconcile.applyHint", { n: actionable.length + p.patches.length })}
                onConfirm={() => apply.mutateAsync({ plan_digest: p.plan_digest })} />
            )}
          </div>
        );
      }}</QueryState>
    </Card>
  );
}
