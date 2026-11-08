import { useMemo, useState } from "react";
import { CopyButton } from "./ui";

export interface DiffLine { kind: "add" | "del" | "ctx" | "hunk" | "meta"; text: string; oldNo?: number; newNo?: number }
export interface DiffFile { path: string; lines: DiffLine[]; additions: number; deletions: number }

/** Parse a unified diff for display (validation happens server-side). */
export function parseDiff(diff: string): DiffFile[] {
  const files: DiffFile[] = [];
  let file: DiffFile | null = null;
  let oldNo = 0;
  let newNo = 0;
  for (const raw of diff.split("\n")) {
    if (raw.startsWith("diff --git") || (raw.startsWith("--- ") && !file)) {
      file = { path: "", lines: [], additions: 0, deletions: 0 };
      files.push(file);
      if (raw.startsWith("diff --git")) {
        const m = raw.match(/ b\/(.+)$/);
        file.path = m ? m[1] : raw;
        continue;
      }
    }
    if (!file) continue;
    if (raw.startsWith("+++ ")) { file.path = raw.slice(4).replace(/^b\//, ""); continue; }
    if (raw.startsWith("--- ") || raw.startsWith("index ")) continue;
    const hunk = raw.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
    if (hunk) {
      oldNo = Number(hunk[1]);
      newNo = Number(hunk[2]);
      file.lines.push({ kind: "hunk", text: raw });
    } else if (raw.startsWith("+")) {
      file.lines.push({ kind: "add", text: raw.slice(1), newNo: newNo++ });
      file.additions++;
    } else if (raw.startsWith("-")) {
      file.lines.push({ kind: "del", text: raw.slice(1), oldNo: oldNo++ });
      file.deletions++;
    } else if (raw.startsWith(" ")) {
      file.lines.push({ kind: "ctx", text: raw.slice(1), oldNo: oldNo++, newNo: newNo++ });
    } else if (raw.trim()) {
      file.lines.push({ kind: "meta", text: raw });
    }
  }
  return files.filter((f) => f.path);
}

const ROW = {
  add: "bg-ok/10", del: "bg-bad/10", ctx: "", hunk: "bg-info/10 text-info", meta: "text-muted",
};
const SIGN = { add: "+", del: "−", ctx: " ", hunk: "", meta: "" };

export function DiffViewer({ diff }: { diff: string }) {
  const files = useMemo(() => parseDiff(diff), [diff]);
  const [filter, setFilter] = useState("");
  const [changesOnly, setChangesOnly] = useState(false);
  const needle = filter.toLowerCase();
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-sm">
          <span className="sr-only">Filter diff lines</span>
          <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Search in diff…"
            className="w-56 rounded-md border border-line bg-sunken px-2 py-1 text-sm" />
        </label>
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={changesOnly} onChange={(e) => setChangesOnly(e.target.checked)} /> changed lines only
        </label>
        <CopyButton text={diff} label="Copy diff" />
      </div>
      {files.map((f) => (
        <div key={f.path} className="overflow-hidden rounded-md border border-line">
          <div className="flex items-center justify-between border-b border-line bg-sunken px-3 py-1.5 text-xs">
            <code>{f.path}</code>
            <span><span className="text-ok">+{f.additions}</span> <span className="text-bad">−{f.deletions}</span></span>
          </div>
          <div className="max-h-[480px] overflow-auto">
            <table className="w-full font-mono text-xs" aria-label={`Diff of ${f.path}`}>
              <tbody>
                {f.lines
                  .filter((l) => (!changesOnly || l.kind === "add" || l.kind === "del" || l.kind === "hunk"))
                  .filter((l) => !needle || l.kind === "hunk" || l.text.toLowerCase().includes(needle))
                  .map((l, i) => (
                    <tr key={i} className={ROW[l.kind]} data-kind={l.kind}>
                      <td className="w-10 select-none px-2 text-right text-muted">{l.oldNo ?? ""}</td>
                      <td className="w-10 select-none px-2 text-right text-muted">{l.newNo ?? ""}</td>
                      <td className="w-4 select-none text-center">{SIGN[l.kind]}</td>
                      <td className="whitespace-pre px-2">{l.text}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}
