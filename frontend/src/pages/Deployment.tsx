import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { getJSON } from "../api";
import { Diff } from "../components/Diff";
import { Card, DepLink, Empty, ErrorBox, KV, Loading, PageHeader, Provider, Sha, Status, Time, duration } from "../components/ui";
import { useApi } from "../live";

const TABS = ["logs", "diff", "raw"] as const;

export default function DeploymentPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as (typeof TABS)[number]) || "logs";
  const { data, error, loading, reload } = useApi<any>(`/api/deployments/${encodeURIComponent(id)}`, ["deployment", "investigation"]);
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} retry={reload} />;
  if (!data) return null;
  const d = data.deployment;
  return (
    <div className="space-y-4">
      <PageHeader
        title={<span className="flex items-center gap-2">{d.service_id} <span className="font-mono text-base text-muted">{d.id}</span></span>}
        sub={<span className="flex flex-wrap items-center gap-2"><Provider name={d.provider} /><Status value={d.status} />
          <span className="text-muted">provider status <code className="font-mono">{d.provider_status}</code></span></span>}
        right={<Link to="/timeline">Timeline</Link>} />
      {data.cause_of.length > 0 && (
        <div className="rounded border border-bad/40 bg-bad-bg px-3 py-2 text-bad" role="note">
          Identified as the cause of {data.cause_of.map((c: any) => <Link key={c.incident_id} to={`/incidents/${c.incident_id}`} className="font-medium text-bad underline">incident #{c.incident_id} ({c.status})</Link>)}.
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        <Card title="Commit">
          <div className="space-y-2 px-4 py-3">
            <div className="font-medium">{data.full_commit_message || "(no message)"}</div>
            <KV items={[
              ["Commit", <Sha sha={d.commit_sha} len={12} />],
              ["Author", d.author || "unknown"],
              ["Trigger", d.trigger || "-"],
              ["Environment", d.environment],
              ["Previous good", data.previous_good ? <><DepLink id={data.previous_good.id} /> <Sha sha={data.previous_good.commit_sha} /></> : <span className="text-faint">none</span>],
            ]} />
          </div>
        </Card>
        <Card title="Stages">
          <ol className="px-4 py-3">
            {[["Queued", d.created_at], ["Build started", d.started_at], [d.status === "failed" ? "Failed" : d.status === "live" || d.status === "superseded" ? "Went live" : "Finished", d.finished_at]].map(([label, at], i) => (
              <li key={i} className="flex items-center justify-between border-l-2 border-border py-1.5 pl-3">
                <span>{label}</span><Time iso={at} />
              </li>
            ))}
            <li className="pl-3 pt-1 text-muted">Duration {duration(d.duration_s)}</li>
          </ol>
        </Card>
      </div>
      <div role="tablist" aria-label="Deployment detail" className="flex gap-1 border-b border-border">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setParams({ tab: t })}
            className={`-mb-px border-b-2 px-3 py-1.5 text-[13.5px] ${tab === t ? "border-accent font-medium" : "border-transparent text-muted hover:text-text"}`}>
            {t === "diff" ? "Diff vs previous good" : t === "logs" ? "Logs" : "Raw payload"}
          </button>
        ))}
      </div>
      {tab === "logs" && <Logs id={d.id} initialQ={params.get("q") ?? ""} />}
      {tab === "diff" && <Compare id={d.id} find={params.get("find")} />}
      {tab === "raw" && (
        <Card title="Raw provider payload (redacted)">
          <pre className="max-h-[60vh] overflow-auto px-4 py-3 font-mono text-[12px]">{JSON.stringify(data.raw, null, 2)}</pre>
        </Card>
      )}
    </div>
  );
}

function Logs({ id, initialQ }: { id: string; initialQ: string }) {
  const [q, setQ] = useState(initialQ);
  const [lines, setLines] = useState<{ n: number; text: string }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const hit = useRef<HTMLLIElement | null>(null);
  const load = async (refresh = false) => {
    setBusy(true);
    try {
      const r = await getJSON<any>(`/api/deployments/${encodeURIComponent(id)}/logs${refresh ? "?refresh=true" : ""}`);
      setLines(r.lines); setError(null);
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  };
  useEffect(() => { load(); }, [id]);
  useEffect(() => { hit.current?.scrollIntoView({ block: "center" }); }, [lines, initialQ]);
  const needle = q.trim().toLowerCase();
  const matches = lines?.filter((l) => needle && l.text.toLowerCase().includes(needle)).length ?? 0;
  let first = true;
  return (
    <Card title="Logs" actions={
      <>
        <label className="sr-only" htmlFor="logq">Search logs</label>
        <input id="logq" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search logs"
               className="w-64 rounded border border-strong bg-panel px-2 py-1 text-[13px]" />
        {needle && <span className="text-xs text-muted">{matches} match(es)</span>}
        <button onClick={() => load(true)} className="text-[13px] text-accent" disabled={busy}>{busy ? "Fetching…" : "Refresh"}</button>
      </>}>
      {error && <ErrorBox error={error} retry={() => load(true)} />}
      {!lines && !error && <Loading what="Fetching logs from the provider" />}
      {lines && lines.length === 0 && <Empty>The provider returned no log lines for this deployment.</Empty>}
      {lines && lines.length > 0 && (
        <ol className="max-h-[60vh] overflow-auto py-2 font-mono text-[12.5px] leading-5">
          {lines.map((l) => {
            const isHit = !!needle && l.text.toLowerCase().includes(needle);
            const ref = isHit && first ? (first = false, hit) : undefined;
            const err = /Traceback|Error|Exited with status|failed/i.test(l.text);
            return (
              <li key={l.n} ref={ref} className={`flex gap-3 px-3 ${isHit ? "bg-hl-bg" : ""}`}>
                <span className="w-10 shrink-0 select-none text-right text-faint">{l.n}</span>
                <span className={`whitespace-pre-wrap break-all ${err ? "text-bad" : ""}`}>{l.text || " "}</span>
              </li>
            );
          })}
        </ol>
      )}
      <div className="border-t border-border px-4 py-1.5 text-xs text-faint">Secrets are redacted before logs are stored. Logs are fetched only when you open them.</div>
    </Card>
  );
}

function Compare({ id, find }: { id: string; find: string | null }) {
  const { data, error, loading, reload } = useApi<any>(`/api/deployments/${encodeURIComponent(id)}/compare`, []);
  if (loading && !data) return <Loading what="Comparing with the previous good deployment" />;
  if (error) return <ErrorBox error={error} retry={reload} />;
  if (!data.base) return <Card title="Diff"><Empty>{data.note || "Nothing to compare with."}</Empty></Card>;
  return (
    <Card title={<>Diff <Sha sha={data.base.commit_sha} /> → <Sha sha={data.head.commit_sha} /></>}
          actions={<span className="text-xs text-muted">vs <DepLink id={data.base.id} /></span>}>
      <div className="border-b border-border px-4 py-2 text-[13px]">
        <div className="text-muted">{data.commits.length} commit(s):</div>
        <ul>{data.commits.map((c: any) => <li key={c.sha}><Sha sha={c.sha} /> {c.message.split("\n")[0]} <span className="text-muted">· {c.author}</span></li>)}</ul>
        {data.files_outside_root > 0 && <div className="mt-1 text-xs text-faint">{data.files_outside_root} changed file(s) outside {data.root_dir}/ hidden (other services in the same repo).</div>}
      </div>
      <Diff files={data.files} find={find} />
    </Card>
  );
}
