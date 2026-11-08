import { useJob } from "../api/hooks";
import { StatusBadge } from "./ui";

/** Shows the real state of a 202-accepted job (no fake progress bars). */
export function JobStatus({ jobId }: { jobId: string | null }) {
  const job = useJob(jobId);
  if (!jobId) return null;
  if (!job.data) return <span className="text-xs text-muted">job {jobId.slice(0, 8)} …</span>;
  const j = job.data;
  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-xs" aria-live="polite">
      job <code>{j.id.slice(0, 8)}</code> <StatusBadge status={j.status} /> attempt {j.attempts}/{j.max_attempts}
      {j.executor === "runner" && j.status === "queued" && <span className="text-muted">waiting for a lab runner</span>}
      {j.error && <span className="text-bad">{String((j.error as Record<string, unknown>).code ?? "")}: {String((j.error as Record<string, unknown>).message ?? "")}</span>}
    </span>
  );
}
