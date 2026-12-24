import { useEffect, useRef } from "react";

export interface FilePatch { filename: string; status?: string; patch: string }

function norm(s: string) { return s.replace(/\s+/g, " ").trim(); }

/** Unified diff with old/new line numbers. Lines containing `find` are highlighted and scrolled to. */
export function Diff({ files, find }: { files: FilePatch[]; find?: string | null }) {
  const firstHit = useRef<HTMLTableRowElement | null>(null);
  useEffect(() => { firstHit.current?.scrollIntoView({ block: "center" }); }, [find, files]);
  const needle = find ? norm(find) : null;
  let hitAssigned = false;
  if (!files.length) return <div className="px-4 py-6 text-muted">No file changes.</div>;
  return (
    <div className="space-y-3 p-3">
      {files.map((f) => {
        let oldN = 0, newN = 0;
        const rows = (f.patch || "").split("\n").map((line, i) => {
          const m = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
          if (m) { oldN = +m[1]; newN = +m[2]; return { i, kind: "hunk" as const, line, o: "", n: "" }; }
          if (line.startsWith("+")) return { i, kind: "add" as const, line, o: "", n: String(newN++) };
          if (line.startsWith("-")) return { i, kind: "del" as const, line, o: String(oldN++), n: "" };
          if (line.startsWith("\\")) return { i, kind: "meta" as const, line, o: "", n: "" };
          const r = { i, kind: "ctx" as const, line, o: String(oldN), n: String(newN) };
          oldN++; newN++;
          return r;
        });
        return (
          <div key={f.filename} className="overflow-hidden rounded border border-border">
            <div className="flex items-center justify-between border-b border-border bg-panel2 px-3 py-1.5 font-mono text-[12.5px]">
              <span>{f.filename}</span><span className="text-faint">{f.status}</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse font-mono text-[12.5px] leading-5">
                <tbody>
                  {rows.map((r) => {
                    const hit = !!needle && r.kind !== "hunk" && norm(r.line.slice(1)).includes(needle);
                    const bg = hit ? "bg-hl-bg" : r.kind === "add" ? "bg-add-bg" : r.kind === "del" ? "bg-del-bg" : r.kind === "hunk" ? "bg-panel2 text-faint" : "";
                    const ref = hit && !hitAssigned ? (hitAssigned = true, firstHit) : undefined;
                    return (
                      <tr key={r.i} ref={ref} className={bg} aria-label={hit ? "Quoted evidence line" : undefined}>
                        <td className="w-10 select-none border-r border-border px-2 text-right text-faint">{r.o}</td>
                        <td className="w-10 select-none border-r border-border px-2 text-right text-faint">{r.n}</td>
                        <td className="whitespace-pre px-2">{r.line || " "}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        );
      })}
    </div>
  );
}
