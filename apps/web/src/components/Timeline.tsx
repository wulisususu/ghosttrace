import type { TimelineItem } from "../api/hooks";
import { timestamp } from "../lib/format";
import { Badge, toneFor } from "./ui";

const KIND_TONE: Record<string, Parameters<typeof Badge>[0]["tone"]> = {
  alert: "warn", transition: "accent", diagnosis: "info", reproduction: "info", patch: "info", verification: "info",
  security: "bad",
};

export function Timeline({ items }: { items: TimelineItem[] }) {
  return (
    <ol className="relative space-y-3 border-l border-line pl-4">
      {items.map((item, i) => (
        <li key={i} className="relative">
          <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border border-panel bg-accent" aria-hidden="true" />
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            <time dateTime={item.at}>{timestamp(item.at)}</time>
            <Badge tone={KIND_TONE[item.kind] ?? (item.kind.includes("fail") ? "bad" : toneFor(item.kind))}>{item.kind}</Badge>
            <span>source: {item.source}</span>
            {item.source_type && <span>· {item.source_type.replace(/_/g, " ")}</span>}
          </div>
          <div className="text-sm">{item.title}</div>
        </li>
      ))}
    </ol>
  );
}
