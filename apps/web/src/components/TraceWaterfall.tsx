import type { Span } from "../api/hooks";
import { useI18n } from "../i18n";
import { ms } from "../lib/format";
import { Badge } from "./ui";

export interface Row { span: Span; depth: number; offset: number; width: number }

/** Order spans parent-first, start-time ordered, and compute bar geometry (percent). */
export function layoutSpans(spans: Span[]): Row[] {
  if (spans.length === 0) return [];
  const start = (s: Span) => new Date(s.started_at ?? s.ended_at).getTime();
  const end = (s: Span) => new Date(s.ended_at).getTime();
  const t0 = Math.min(...spans.map(start));
  const t1 = Math.max(...spans.map(end));
  const total = Math.max(1, t1 - t0);
  const ids = new Set(spans.map((s) => s.span_id));
  const children = new Map<string, Span[]>();
  const roots: Span[] = [];
  for (const s of spans) {
    if (s.parent_span_id && ids.has(s.parent_span_id)) {
      const list = children.get(s.parent_span_id) ?? [];
      list.push(s);
      children.set(s.parent_span_id, list);
    } else {
      roots.push(s);
    }
  }
  const rows: Row[] = [];
  const visit = (s: Span, depth: number) => {
    rows.push({ span: s, depth, offset: ((start(s) - t0) / total) * 100, width: Math.max(0.5, ((end(s) - start(s)) / total) * 100) });
    for (const c of (children.get(s.span_id) ?? []).sort((a, b) => start(a) - start(b))) visit(c, depth + 1);
  };
  for (const r of roots.sort((a, b) => start(a) - start(b))) visit(r, 0);
  return rows;
}

export function TraceWaterfall({ spans, onSelect, selectedId }: { spans: Span[]; onSelect?: (s: Span) => void; selectedId?: string | null }) {
  const rows = layoutSpans(spans);
  const { t } = useI18n();
  const times = spans.flatMap((s) => [new Date(s.started_at ?? s.ended_at).getTime(), new Date(s.ended_at).getTime()]);
  const total = times.length ? Math.max(1, Math.max(...times) - Math.min(...times)) : 0;
  return (
    <div className="flex flex-col" role="list" aria-label={t("waterfall.label")}>
      {total > 0 && (
        <div className="hidden grid-cols-[minmax(220px,38%)_1fr] gap-2 md:grid" aria-hidden="true">
          <span />
          <div className="flex justify-between border-b border-line pb-1 font-mono text-[11px] text-muted">
            {[0, 0.25, 0.5, 0.75, 1].map((f) => <span key={f}>{ms(Math.round(total * f))}</span>)}
          </div>
        </div>
      )}
      {rows.map(({ span, depth, offset, width }) => {
        const failed = span.status === "error" || (span.http_status ?? 0) >= 500 || (span.exceptions ?? []).length > 0;
        const selected = selectedId === span.span_id;
        return (
          <button key={span.span_id} role="listitem" onClick={() => onSelect?.(span)} aria-pressed={selected}
            className={`grid w-full grid-cols-1 items-center gap-2 border-b border-hair py-1.5 text-left text-xs md:grid-cols-[minmax(220px,38%)_1fr] ${selected ? "bg-sunken outline outline-2 -outline-offset-2 outline-fg" : "hover:bg-sunken"}`}>
            <div className="flex min-w-0 items-center gap-1.5" style={{ paddingLeft: depth * 14 }}>
              <span className="shrink-0 font-mono text-muted">{span.service}</span>
              <span className="truncate">{span.name}</span>
              {failed && <Badge tone="bad" icon="">{span.http_status ?? "error"}</Badge>}
            </div>
            <div className="relative h-4 bg-sunken" title={`${ms(span.duration_ms)}`}>
              <div className={`absolute h-4 ${failed ? "bg-accent" : "bg-fg"}`}
                style={{ left: `${offset}%`, width: `${width}%` }} />
              <span className="absolute right-1 top-0 bg-bg/80 px-0.5 font-mono text-[10px]">{ms(span.duration_ms)}</span>
            </div>
          </button>
        );
      })}
    </div>
  );
}
