import { Link } from "react-router-dom";
import { Badge, Card, Table } from "./ui";
import { useI18n, type Key } from "../i18n";
import { shortId, timestamp } from "../lib/format";

/** Derived by the API from the recorded alerts (spec incident-workflow-reconciliation); never stored. */
export interface AlertRecovery {
  alert_id: string; rule_id: string; state: string; evidence: string; failed_operation: string | null;
  recovery_operation: string | null; recovery_event_id: string | null; recovered_at: string | null;
  attribution: string | null; attribution_ref: Record<string, string | null>;
}
export interface Recovery { evidence?: string; attribution?: string | null; alerts?: AlertRecovery[] }
export interface TransitionRow { from: string; to: string; actor_id: string; reason: string; basis: Record<string, unknown>; at: string }

const EVIDENCE_TONE: Record<string, "done" | "hot" | "sim" | "progress"> = {
  business: "done", health_check_legacy: "hot", mixed: "hot", other: "sim", open: "progress", none: "sim",
};

export function RecoveryCard({ recovery, transitions }: { recovery: Recovery; transitions: TransitionRow[] }) {
  const { t } = useI18n();
  const evidence = recovery.evidence ?? "none";
  const reconciled = [...transitions].reverse().find((tr) => tr.basis && tr.basis.reconcile === true);
  if (evidence === "open" && !reconciled) return null;
  const alerts = recovery.alerts ?? [];
  return (
    <Card index="R" title={t("recovery.title")} variant="boxed">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={EVIDENCE_TONE[evidence] ?? "sim"} icon="">{t(`recovery.evidence.${evidence}` as Key)}</Badge>
        {recovery.attribution && (
          <Badge tone={recovery.attribution === "own_patch" ? "done" : "progress"} icon="">
            {t(`recovery.attribution.${recovery.attribution}` as Key)}
          </Badge>
        )}
      </div>
      <p className="mt-2 text-sm">{t(`recovery.explain.${evidence}` as Key)}</p>
      {recovery.attribution && <p className="mt-1 text-sm">{t(`recovery.explainAttribution.${recovery.attribution}` as Key)}</p>}
      {reconciled && (
        <div className="mt-3 border-l-[3px] border-accent pl-3 text-sm" data-testid="reconciled">
          <div className="font-mono text-xs uppercase">
            {t("recovery.reconciled", { from: reconciled.from, to: reconciled.to, at: timestamp(reconciled.at) })}
            {typeof reconciled.basis.class === "string" ? ` · ${reconciled.basis.class}` : ""}
          </div>
          <div className="mt-1 break-words">{reconciled.reason}</div>
          <div className="mt-1 font-mono text-xs">{t("recovery.reconciledBy", { actor: reconciled.actor_id, by: String(reconciled.basis.requested_by ?? "—") })}</div>
        </div>
      )}
      {alerts.length > 0 && (
        <div className="mt-3">
          <Table minWidth={620} head={[t("recovery.colRule"), t("recovery.colFailed"), t("recovery.colEvidence"), t("recovery.colRecoveredBy"), t("recovery.colAttribution")]}
            rows={alerts.map((a) => [
              a.rule_id,
              <span key="f" className="break-all font-mono text-xs">{a.failed_operation ?? "—"}</span>,
              t(`recovery.evidence.${a.evidence}` as Key),
              <span key="r" className="break-all font-mono text-xs">{a.recovery_operation ?? (a.evidence === "health_check_legacy" ? "/health" : "—")}{a.recovered_at ? ` · ${timestamp(a.recovered_at)}` : ""}</span>,
              a.attribution ? <span key="a">{t(`recovery.attribution.${a.attribution}` as Key)}{a.attribution_ref?.incident_id
                ? <> · <Link to={`/incidents/${a.attribution_ref.incident_id}`}>{shortId(a.attribution_ref.incident_id)}</Link></> : null}</span> : "—",
            ])} />
        </div>
      )}
    </Card>
  );
}
