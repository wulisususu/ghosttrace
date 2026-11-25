import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import { useI18n } from "../i18n";

/*
 * "Lab Report" primitives. States are told apart by shape and a word, never by
 * colour alone: signal fill = needs a human / failed, ink fill = done / live,
 * outline = in progress, dashed outline = simulated (not a real execution),
 * grey outline = off / not configured.
 */
export type Tone = "hot" | "done" | "progress" | "sim" | "off";
type LegacyTone = "ok" | "bad" | "warn" | "info" | "muted" | "accent";

const TONE: Record<Tone, string> = {
  hot: "border-accent bg-accent text-accent-ink",
  done: "border-fg bg-fg text-bg",
  progress: "border-fg text-fg",
  sim: "border-dashed border-fg text-fg",
  off: "border-hair text-muted",
};
const LEGACY: Record<LegacyTone, Tone> = { ok: "done", bad: "hot", warn: "hot", info: "progress", muted: "off", accent: "progress" };
const ICON: Record<string, string> = { ok: "✓", bad: "✕", warn: "!", info: "◌", muted: "•", accent: "◆", sim: "◇" };

/** Status vocabulary → (tone, icon). */
const STATUS: Record<string, LegacyTone> = {
  connected: "ok", healthy: "ok", succeeded: "ok", passed: "ok", verified: "ok", resolved: "ok", restored: "ok",
  allow: "ok", supported: "ok", reproduced: "ok", applied_to_lab: "ok", consumed: "ok", online: "ok", approved: "ok",
  intact: "ok", live_execution: "ok", trusted: "ok", real: "ok",
  failed: "bad", deny: "bad", blocked: "bad", dead: "bad", restore_failed: "bad", contradicted: "bad", rejected: "bad",
  disconnected: "bad", error: "bad", revoked: "bad", tampered: "bad", timed_out: "bad", interrupted: "bad", critical: "bad",
  degraded: "warn", stale: "warn", flaky: "warn", partial: "warn", ask: "warn", inconclusive: "warn",
  insufficient_evidence: "warn", detected: "warn", open: "warn", high: "warn", firing: "warn",
  needs_attention: "warn", requested: "info", fault_committed: "info", restore_requested: "info", restore_committed: "info",
  running: "info", verifying: "info", investigating: "info", patch_proposed: "info", proposed: "info", preparing: "info",
  restoring: "info", acknowledged: "info", contained: "info", leased: "info", recorded_response_replay: "info", medium: "info",
  awaiting_approval: "accent", approved_for_lab: "accent", active: "accent",
  queued: "muted", not_run: "muted", unsupported: "muted", not_configured: "muted", expired: "muted", cancelled: "muted",
  superseded: "muted", offline: "muted", none: "muted", low: "muted", unknown: "muted",
};

export function toneFor(status?: string | null): LegacyTone {
  return STATUS[(status ?? "").toLowerCase()] ?? "muted";
}

export function Badge({ tone = "muted", children, title, icon }: {
  tone?: Tone | LegacyTone; children: ReactNode; title?: string; icon?: string;
}) {
  const resolved: Tone = (tone in LEGACY ? LEGACY[tone as LegacyTone] : tone) as Tone;
  const glyph = icon ?? ICON[tone] ?? "";
  return (
    <span title={title} className={`inline-flex max-w-full items-center gap-1 whitespace-nowrap border-[1.5px] px-1.5 py-px font-mono text-[11.5px] font-medium uppercase leading-5 ${TONE[resolved]}`}>
      {glyph && <span aria-hidden="true">{glyph}</span>}
      <span className="truncate">{children}</span>
    </span>
  );
}

export function StatusBadge({ status, label }: { status?: string | null; label?: string }) {
  const { status: statusLabel } = useI18n();
  return <Badge tone={toneFor(status)}>{label ?? statusLabel(status)}</Badge>;
}

export function SeverityBadge({ severity }: { severity?: string | null }) {
  return <Badge tone={severity === "P1" || severity === "P2" ? "hot" : "progress"} icon="">{severity ?? "—"}</Badge>;
}

/** Where a fact came from, and whether it was a real run. */
export function SourceTag({ sourceType, executionMode }: { sourceType?: string | null; executionMode?: string | null }) {
  const { t, status } = useI18n();
  return (
    <span className="inline-flex flex-wrap gap-1">
      {sourceType && <Badge tone={sourceType === "live_execution" ? "done" : sourceType === "synthetic_fixture" ? "sim" : "progress"} icon="">{status(sourceType)}</Badge>}
      {executionMode && (
        <Badge tone={executionMode === "real" ? "done" : "sim"} icon={executionMode === "real" ? "✓" : "◇"}
          title={executionMode === "simulated" ? t("source.simulatedHint") : t("source.realHint")}>
          {executionMode === "real" ? t("source.real") : t("source.simulated")}
        </Badge>
      )}
    </span>
  );
}

/** A report section: 3 px rule, mono number, expanded uppercase title. Variants: ink box, signal box. */
export function Card({ title, actions, children, className = "", index, variant = "section" }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; index?: string;
  variant?: "section" | "boxed" | "ink" | "signal";
}) {
  const shell = {
    section: "border-t-[3px] border-line pt-2.5",
    boxed: "border-2 border-line bg-panel p-4",
    ink: "scope-invert p-4",
    signal: "bg-accent p-4 text-accent-ink",
  }[variant];
  return (
    <section className={`min-w-0 ${shell} ${className}`}>
      {(title || actions) && (
        <header className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          {index && <span className="font-mono text-xs">{index}</span>}
          {title && <h2 className="font-wide text-[15px] font-extrabold uppercase tracking-[0.02em]">{title}</h2>}
          {actions && <div className="ml-auto flex flex-wrap items-center gap-2 text-sm">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, hint, to, highlight, dim }: {
  label: string; value: ReactNode; hint?: ReactNode; to?: string; highlight?: boolean; dim?: boolean;
}) {
  const body = (
    <div className={`flex h-full min-w-0 flex-col gap-1 p-4 ${highlight ? "bg-accent text-accent-ink" : "border-t-[3px] border-line"}`}>
      <div className="font-mono text-xs uppercase">{label}</div>
      <div className={`font-wide text-5xl font-black leading-none tracking-tight tabular ${dim ? "text-muted" : ""}`}>{value}</div>
      {hint && <div className="text-[13px]">{hint}</div>}
    </div>
  );
  return to ? <Link to={to} className="block no-underline hover:bg-sunken">{body}</Link> : body;
}

export function Loading({ label }: { label?: string }) {
  const { t } = useI18n();
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2 py-6 font-mono text-xs uppercase text-muted">
      <span className="h-3 w-3 animate-pulse bg-accent" aria-hidden="true" /> {label ?? t("common.loading")}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="border-2 border-dashed border-hair px-6 py-10">
      <div className="font-wide text-lg font-extrabold">{title}</div>
      {children && <div className="mt-2 max-w-2xl text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  const e = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="border-2 border-accent bg-accent/15 p-4 text-sm">
      <div className="font-semibold">✕ {e ? `${e.code}: ${e.message}` : String((error as Error)?.message ?? error)}</div>
      {e?.requestId && <div className="mt-1 font-mono text-xs">{t("common.requestId")} <code>{e.requestId}</code></div>}
      {onRetry && <button className="mt-2 font-semibold underline" onClick={onRetry}>{t("common.retry")}</button>}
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

const BUTTON = {
  default: "border-fg bg-transparent text-fg hover:bg-sunken",
  primary: "border-accent bg-accent text-accent-ink hover:brightness-95",
  danger: "border-fg bg-fg text-bg hover:opacity-90",
};

export function buttonClass(variant: keyof typeof BUTTON = "default"): string {
  return `inline-flex min-h-[44px] items-center justify-center gap-2 border-2 px-4 text-[13px] font-bold uppercase tracking-[0.04em] no-underline disabled:cursor-not-allowed disabled:border-hair disabled:bg-transparent disabled:text-muted ${BUTTON[variant]}`;
}

export function Button({ children, onClick, disabled, variant = "default", type = "button", title }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; variant?: keyof typeof BUTTON;
  type?: "button" | "submit"; title?: string;
}) {
  return <button type={type} title={title} disabled={disabled} onClick={onClick} className={buttonClass(variant)}>{children}</button>;
}

/**
 * Two-step confirmation for side-effecting actions; disables itself while the
 * request runs so a double click cannot submit twice.
 */
export function ConfirmButton({ label, confirmLabel, onConfirm, variant = "primary", disabled, description }: {
  label: string; confirmLabel?: string; onConfirm: () => Promise<unknown>; variant?: "primary" | "danger";
  disabled?: boolean; description?: ReactNode;
}) {
  const { t } = useI18n();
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
    <div className="inline-flex flex-wrap items-center gap-2 border-2 border-dashed border-fg p-1.5" role="group" aria-label={t("common.confirm", { label })}>
      {description && <span className="min-w-0 px-1 text-xs">{description}</span>}
      <Button variant={variant} disabled={busy} onClick={async () => {
        setBusy(true);
        try { await onConfirm(); setArmed(false); } catch (e) { setError(e); setArmed(false); } finally { setBusy(false); }
      }}>{busy ? t("common.working") : confirmLabel ?? t("common.confirm", { label: label.toLowerCase() })}</Button>
      <Button disabled={busy} onClick={() => setArmed(false)}>{t("common.cancel")}</Button>
    </div>
  );
}

export function KeyValue({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-[max-content_1fr]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-mono text-xs uppercase text-muted sm:pt-0.5">{k}</dt>
          <dd className="min-w-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Mono({ children }: { children: ReactNode }) {
  return <code className="break-all bg-sunken px-1 py-px font-mono text-xs">{children}</code>;
}

export function Table({ head, rows, empty, minWidth = 640 }: { head: string[]; rows: ReactNode[][]; empty?: ReactNode; minWidth?: number }) {
  if (rows.length === 0 && empty) return <>{empty}</>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm" style={{ minWidth }}>
        <thead>
          <tr>{head.map((h, i) => <th key={`${h}-${i}`} className="whitespace-nowrap border-b-[3px] border-line py-2 pr-3 font-mono text-xs font-medium uppercase">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((cells, i) => (
            <tr key={i} className="align-baseline hover:bg-sunken">
              {cells.map((c, j) => <td key={j} className="border-b border-hair py-3 pr-3">{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function JsonBlock({ value }: { value: unknown }) {
  return <pre className="max-h-80 overflow-auto border border-hair bg-sunken p-3 font-mono text-xs">{JSON.stringify(value, null, 2)}</pre>;
}

export function CopyButton({ text, label }: { text: string; label?: string }) {
  const { t } = useI18n();
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const copy = async () => {
    try {
      if (!navigator.clipboard) throw new Error("clipboard unavailable");
      await navigator.clipboard.writeText(text);
      setState("done");
    } catch {
      setState("failed"); // never claim a copy that did not happen; the value stays selectable
    }
    setTimeout(() => setState("idle"), 2000);
  };
  return (
    <Button onClick={copy}>
      {state === "done" ? t("common.copied") : state === "failed" ? t("common.copyFailed") : label ?? t("common.copy")}
    </Button>
  );
}

/** A full content digest (never truncated), selectable, with a copy button. */
export function Digest({ value, copy = true }: { value: string; copy?: boolean }) {
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-2">
      <code data-testid="digest" className="min-w-0 select-all break-all bg-sunken px-1 py-px font-mono text-xs text-fg">{value}</code>
      {copy && <CopyButton text={value} />}
    </span>
  );
}

export function Select({ label, value, onChange, options }: {
  label: string; value: string; onChange: (value: string) => void; options: { value: string; label: string }[];
}) {
  return (
    <label className="flex min-w-0 flex-col gap-1">
      <span className="font-mono text-xs uppercase">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="field-input min-w-0 max-w-full">
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </label>
  );
}

/** Segmented filter: one choice of a few, like the incident state switch. */
export function Segmented({ label, value, onChange, options }: {
  label: string; value: string; onChange: (value: string) => void; options: { value: string; label: string }[];
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap border-2 border-fg">
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onChange(o.value)}
          className={`min-h-[40px] border-r-2 border-fg px-3.5 text-[13px] font-bold uppercase last:border-r-0 ${value === o.value ? "bg-fg text-bg" : "hover:bg-sunken"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

function shortValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.map((v) => (typeof v === "object" ? JSON.stringify(v) : String(v))).join(", ") : "—";
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>).map(([k, v]) => `${k} ${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ") || "—";
  }
  return String(value);
}

/** Key/value view of a free-form API object (manifest, environment, settings group). Keys are API names. */
export function AutoKV({ value, mono = true, translate }: {
  value: Record<string, unknown> | null | undefined; mono?: boolean; translate?: (v: string) => string;
}) {
  const entries = Object.entries(value ?? {});
  if (entries.length === 0) return <span className="text-muted">—</span>;
  return (
    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
      {entries.map(([k, v]) => {
        const text = shortValue(v);
        return (
          <div key={k} className="contents">
            <dt className="font-mono text-xs text-muted">{k}</dt>
            <dd className={`min-w-0 break-words ${mono ? "font-mono text-xs" : ""}`}>{translate && typeof v === "string" ? translate(text) : text}</dd>
          </div>
        );
      })}
    </dl>
  );
}
