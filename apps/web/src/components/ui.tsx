import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";

type Tone = "ok" | "bad" | "warn" | "info" | "muted" | "accent";

const TONE: Record<Tone, string> = {
  ok: "text-ok border-ok/40 bg-ok/10",
  bad: "text-bad border-bad/40 bg-bad/10",
  warn: "text-warn border-warn/40 bg-warn/10",
  info: "text-info border-info/40 bg-info/10",
  muted: "text-muted border-line bg-sunken",
  accent: "text-accent border-accent/40 bg-accent/10",
};
const ICON: Record<Tone, string> = { ok: "✓", bad: "✕", warn: "!", info: "i", muted: "•", accent: "◆" };

/** Status vocabulary → tone. Every badge shows an icon AND text (never colour alone). */
const STATUS_TONE: Record<string, Tone> = {
  connected: "ok", healthy: "ok", succeeded: "ok", passed: "ok", verified: "ok", resolved: "ok", restored: "ok",
  allow: "ok", supported: "ok", reproduced: "ok", applied_to_lab: "ok", consumed: "ok", online: "ok", approved: "ok",
  failed: "bad", deny: "bad", blocked: "bad", dead: "bad", restore_failed: "bad", contradicted: "bad", rejected: "bad",
  disconnected: "bad", error: "bad", revoked: "bad",
  degraded: "warn", stale: "warn", flaky: "warn", partial: "warn", ask: "warn", running: "info", queued: "muted",
  inconclusive: "warn", insufficient_evidence: "warn", not_run: "muted", unsupported: "muted", not_configured: "muted",
  awaiting_approval: "accent", verifying: "info", investigating: "info", detected: "warn", patch_proposed: "info",
  proposed: "info", approved_for_lab: "accent", preparing: "info", restoring: "info", open: "warn", acknowledged: "info",
  active: "accent", expired: "muted", cancelled: "muted", superseded: "muted", offline: "muted",
};

export function toneFor(status?: string | null): Tone {
  return STATUS_TONE[(status ?? "").toLowerCase()] ?? "muted";
}

export function Badge({ tone = "muted", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-xs font-medium ${TONE[tone]}`}>
      <span aria-hidden="true">{ICON[tone]}</span>
      {children}
    </span>
  );
}

export function StatusBadge({ status, label }: { status?: string | null; label?: string }) {
  const text = (label ?? status ?? "unknown").replace(/_/g, " ");
  return <Badge tone={toneFor(status)}>{text}</Badge>;
}

/** Where a fact came from, and whether it was a real run. */
export function SourceTag({ sourceType, executionMode }: { sourceType?: string | null; executionMode?: string | null }) {
  return (
    <span className="inline-flex gap-1">
      {sourceType && <Badge tone={sourceType === "live_execution" ? "info" : "muted"}>{sourceType.replace(/_/g, " ")}</Badge>}
      {executionMode && (
        <Badge tone={executionMode === "real" ? "ok" : "warn"} title={executionMode === "simulated"
          ? "Produced by a simulated runner — not proof of real execution" : "Executed in the real lab sandbox"}>
          {executionMode === "real" ? "real run" : "SIMULATED"}
        </Badge>
      )}
    </span>
  );
}

export function Card({ title, actions, children, className = "" }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={`min-w-0 rounded-lg border border-line bg-panel ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
          <h2 className="text-sm font-semibold">{title}</h2>
          {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, to }: { label: string; value: ReactNode; hint?: string; to?: string }) {
  const body = (
    <div className="rounded-lg border border-line bg-panel p-4 hover:border-accent/50">
      <div className="text-xs uppercase tracking-wide text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-1 text-xs text-muted">{hint}</div>}
    </div>
  );
  return to ? <Link to={to}>{body}</Link> : body;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2 py-6 text-muted">
      <span className="h-3 w-3 animate-pulse rounded-full bg-accent" aria-hidden="true" /> {label}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-line px-6 py-10 text-center">
      <div className="font-medium">{title}</div>
      {children && <div className="mx-auto mt-2 max-w-xl text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const e = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="rounded-lg border border-bad/40 bg-bad/10 p-4 text-sm">
      <div className="font-medium text-bad">✕ {e ? `${e.code}: ${e.message}` : String((error as Error)?.message ?? error)}</div>
      {e?.requestId && <div className="mt-1 text-xs text-muted">request id <code>{e.requestId}</code></div>}
      {onRetry && <button className="mt-2 underline" onClick={onRetry}>Retry</button>}
    </div>
  );
}

export function QueryState<T>({ query, empty, children }: {
  query: { isLoading: boolean; error: unknown; data: T | undefined; refetch: () => unknown };
  empty?: (data: T) => ReactNode | null;
  children: (data: T) => ReactNode;
}) {
  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  if (query.data === undefined) return <Loading />;
  const emptyNode = empty?.(query.data);
  return <>{emptyNode ?? children(query.data)}</>;
}

export function Button({ children, onClick, disabled, variant = "default", type = "button", title }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; variant?: "default" | "primary" | "danger";
  type?: "button" | "submit"; title?: string;
}) {
  const styles = {
    default: "border-line bg-panel hover:bg-sunken",
    primary: "border-accent bg-accent text-white hover:opacity-90",
    danger: "border-bad bg-bad text-white hover:opacity-90",
  }[variant];
  return (
    <button type={type} title={title} disabled={disabled} onClick={onClick}
      className={`rounded-md border px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${styles}`}>
      {children}
    </button>
  );
}

/**
 * Two-step confirmation for side-effecting actions; disables itself while the
 * request runs so a double click cannot submit twice.
 */
export function ConfirmButton({ label, confirmLabel, onConfirm, variant = "primary", disabled, description }: {
  label: string; confirmLabel?: string; onConfirm: () => Promise<unknown>; variant?: "primary" | "danger";
  disabled?: boolean; description?: string;
}) {
  const [armed, setArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (!armed) {
    return (
      <div className="inline-flex flex-col gap-1">
        <Button variant={variant} disabled={disabled || busy} onClick={() => { setArmed(true); setError(null); }}>{label}</Button>
        {error ? <ErrorState error={error} /> : null}
      </div>
    );
  }
  return (
    <div className="inline-flex flex-wrap items-center gap-2 rounded-md border border-warn/50 bg-warn/10 px-2 py-1" role="group" aria-label={`Confirm ${label}`}>
      {description && <span className="text-xs">{description}</span>}
      <Button variant={variant} disabled={busy} onClick={async () => {
        setBusy(true);
        try { await onConfirm(); setArmed(false); } catch (e) { setError(e); setArmed(false); } finally { setBusy(false); }
      }}>{busy ? "Working…" : confirmLabel ?? `Confirm ${label.toLowerCase()}`}</Button>
      <Button disabled={busy} onClick={() => setArmed(false)}>Cancel</Button>
    </div>
  );
}

export function KeyValue({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-[max-content_1fr]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Mono({ children }: { children: ReactNode }) {
  return <code className="rounded bg-sunken px-1 py-0.5 text-xs">{children}</code>;
}

export function Table({ head, rows, empty }: { head: string[]; rows: ReactNode[][]; empty?: ReactNode }) {
  if (rows.length === 0 && empty) return <>{empty}</>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-sm">
        <thead className="border-b border-line text-xs uppercase tracking-wide text-muted">
          <tr>{head.map((h) => <th key={h} className="px-2 py-2 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((cells, i) => (
            <tr key={i} className="border-b border-line/60 align-top hover:bg-sunken/60">
              {cells.map((c, j) => <td key={j} className="px-2 py-2">{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function JsonBlock({ value }: { value: unknown }) {
  return (
    <pre className="max-h-80 overflow-auto rounded-md bg-sunken p-3 text-xs">{JSON.stringify(value, null, 2)}</pre>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button onClick={async () => { await navigator.clipboard?.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); }}>
      {done ? "Copied ✓" : label}
    </Button>
  );
}
