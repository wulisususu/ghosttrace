import { useJob } from "../api/hooks";
import { useI18n } from "../i18n";
import { StatusBadge } from "./ui";

/** Shows the real state of a 202-accepted job (no fake progress bars). */
export function JobStatus({ jobId }: { jobId: string | null }) {
  const job = useJob(jobId);
  const { t } = useI18n();
  if (!jobId) return null;
  if (!job.data) return <span className="font-mono text-xs text-muted">{t("job.job")} {jobId.slice(0, 8)} …</span>;
  const j = job.data;
  return (
    <span className="inline-flex flex-wrap items-center gap-2 font-mono text-xs" aria-live="polite">
      {t("job.job")} <code>{j.id.slice(0, 8)}</code> <StatusBadge status={j.status} /> {t("job.attempt", { a: j.attempts, m: j.max_attempts })}
      {j.executor === "runner" && j.status === "queued" && <span className="text-muted">{t("job.waiting")}</span>}
      {j.error && <span className="text-bad">{String((j.error as Record<string, unknown>).code ?? "")}: {String((j.error as Record<string, unknown>).message ?? "")}</span>}
    </span>
  );
}
