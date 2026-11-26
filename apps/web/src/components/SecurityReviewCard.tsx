import { useState } from "react";
import { Link } from "react-router-dom";
import { useAction, type IncidentDetail } from "../api/hooks";
import { hasRole, useRoles } from "./Layout";
import { Badge, Card, ConfirmButton, KeyValue } from "./ui";
import { useI18n } from "../i18n";
import { timestamp } from "../lib/format";

const CONTAIN_FROM = ["detected", "investigating", "insufficient_evidence"];

type Transition = { from: string; to: string; actor_id: string; reason: string; basis: Record<string, unknown>; at: string };

/**
 * A blocked dangerous tool call (R14) is a security event, not a business fault: its alerts never "recover", because
 * the only success of that operation would be running the forbidden tool. An approver records the review instead
 * (spec historical-alert-reconciliation); the alerts and security events stay as recorded.
 */
export function SecurityReviewCard({ incident }: { incident: IncidentDetail }) {
  const { t } = useI18n();
  const roles = useRoles();
  const [note, setNote] = useState("");
  const review = useAction<{ expected_version: number; note: string }, unknown>(
    `/api/v1/incidents/${incident.id}/security-review`, [["incident", incident.id], ["timeline", incident.id], ["overview"]]);
  const alerts = (incident.alerts ?? []) as { id: string; rule_id: string; state: string; starts_at: string }[];
  const reviewed = [...((incident.transitions ?? []) as unknown as Transition[])].reverse()
    .find((tr) => tr.to === "contained");
  const canReview = hasRole(roles, "approver") && CONTAIN_FROM.includes(incident.workflow_status);
  return (
    <Card index="S" title={t("securityReview.title")} variant="boxed">
      <p className="text-sm">{t("securityReview.explain")}</p>
      <ul className="mt-2 flex flex-col gap-1">
        {alerts.filter((a) => a.rule_id === "R14").map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-2 font-mono text-xs">
            <span>R14 · {timestamp(a.starts_at)}</span>
            <Badge tone="hot" icon="✕">{t("securityReview.blocked")}</Badge>
            <Link to="/security?decision=deny">{t("securityReview.events")}</Link>
          </li>
        ))}
      </ul>
      {incident.workflow_status === "contained" && reviewed && (
        <div className="mt-3 border-l-[3px] border-accent pl-3 text-sm" data-testid="contained">
          <KeyValue rows={[
            [t("securityReview.reviewer"), reviewed.actor_id],
            [t("securityReview.at"), timestamp(reviewed.at)],
            [t("securityReview.note"), String(reviewed.basis.note ?? "—")],
            [t("securityReview.executed"), String(reviewed.basis.executed_count ?? "—")],
          ]} />
          <p className="mt-2 font-mono text-xs">{t("securityReview.notAFix")}</p>
        </div>
      )}
      {canReview && (
        <div className="mt-3 flex flex-col gap-2">
          <label className="flex flex-col gap-1">
            <span className="font-mono text-xs uppercase">{t("securityReview.note")}</span>
            <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} className="field-input"
              placeholder={t("securityReview.notePlaceholder")} />
          </label>
          <ConfirmButton label={t("securityReview.submit")} description={t("securityReview.submitHint")} disabled={note.trim().length < 3}
            onConfirm={() => review.mutateAsync({ expected_version: incident.row_version, note: note.trim() })} />
        </div>
      )}
    </Card>
  );
}
