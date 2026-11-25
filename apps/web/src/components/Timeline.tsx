import type { TimelineItem } from "../api/hooks";
import { useI18n } from "../i18n";
import { timestamp } from "../lib/format";
import { Badge, Digest, toneFor } from "./ui";

const KIND_TONE: Record<string, Parameters<typeof Badge>[0]["tone"]> = {
  alert: "hot", transition: "progress", diagnosis: "progress", reproduction: "progress", patch: "progress",
  verification: "progress", security: "hot", approval: "done", lab_apply: "progress",
};

export function Timeline({ items }: { items: TimelineItem[] }) {
  const { t, status } = useI18n();
  return (
    <ol className="flex flex-col">
      {items.map((item, i) => (
        <li key={i} className="grid gap-x-4 gap-y-1 border-b border-hair py-2.5 sm:grid-cols-[190px_minmax(0,1fr)]">
          <time dateTime={item.at} className="font-mono text-xs">{timestamp(item.at)}</time>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={KIND_TONE[item.kind] ?? (item.kind.includes("fail") ? "hot" : toneFor(item.kind))}>{item.kind}</Badge>
              <span className="font-semibold">{item.title}</span>
            </div>
            <div className="mt-0.5 font-mono text-xs text-muted">
              {t("timeline.source", { source: item.source })}{item.source_type ? ` · ${status(item.source_type)}` : ""}
              {item.ref ? <> · <span data-testid="timeline-ref" className="break-all">{item.ref}</span></> : null}
            </div>
            {typeof item.detail?.patch_digest === "string" && <div className="mt-1"><Digest value={item.detail.patch_digest} copy={false} /></div>}
          </div>
        </li>
      ))}
    </ol>
  );
}
