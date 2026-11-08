import type { Span } from "../api/hooks";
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

export function TraceWaterfall({ spans, onSelect }: { spans: Span[]; onSelect?: (s: Span) => void }) {
  const rows = layoutSpans(spans);
  return (
    <div className="space-y-1" role="list" aria-label="Trace waterfall">
      {rows.map(({ span, depth, offset, width }) => {
        const failed = span.status === "error" || (span.http_status ?? 0) >= 500 || (span.exceptions ?? []).length > 0;
        return (
          <button key={span.span_id} role="listitem" onClick={() => onSelect?.(span)}
            className="grid w-full grid-cols-1 items-center gap-2 rounded px-1 py-1 text-left text-xs hover:bg-sunken md:grid-cols-[minmax(220px,38%)_1fr]">
            <div className="flex min-w-0 items-center gap-1" style={{ paddingLeft: depth * 14 }}>
              <span className="shrink-0 rounded bg-sunken px-1 text-muted">{span.service}</span>
              <span className="truncate">{span.name}</span>
              {failed && <Badge tone="bad">{span.http_status ?? "error"}</Badge>}
            </div>
            <div className="relative h-4 rounded bg-sunken" title={`${ms(span.duration_ms)}`}>
              <div className={`absolute h-4 rounded ${failed ? "bg-bad/70" : "bg-accent/60"}`}
                style={{ left: `${offset}%`, width: `${width}%` }} />
              <span className="absolute right-1 top-0 text-[10px] text-muted">{ms(span.duration_ms)}</span>
            </div>
          </button>
        );
      })}
    </div>
  );
}
