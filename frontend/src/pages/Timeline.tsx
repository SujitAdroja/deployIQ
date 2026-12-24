import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import type { Deployment, Incident } from "../api";
import { Card, DepLink, Empty, ErrorBox, Loading, PageHeader, Provider, Sha, Status, Time, clock, duration, parseTime } from "../components/ui";
import { useApi } from "../live";

type TIncident = Incident & { cause_deployment: string | null; cause_status: string | null };

export default function Timeline() {
  const [service, setService] = useState("");
  const [provider, setProvider] = useState("");
  const [status, setStatus] = useState("");
  const [hours, setHours] = useState("6");
  const qs = new URLSearchParams({ hours, ...(service && { service }), ...(provider && { provider }), ...(status && { status }) });
  const { data, error, loading, reload } = useApi<{ deployments: Deployment[]; incidents: TIncident[] }>(
    `/api/timeline?${qs}`, ["deployment", "incident", "investigation"]);
  const { data: services } = useApi<any[]>("/api/services", ["reset"]);

  const rows = useMemo(() => {
    if (!data) return [];
    const items: ({ kind: "dep"; at: number; d: Deployment } | { kind: "inc"; at: number; i: TIncident })[] = [];
    data.deployments.forEach((d) => items.push({ kind: "dep", at: parseTime(d.created_at)?.getTime() ?? 0, d }));
    data.incidents.forEach((i) => items.push({ kind: "inc", at: parseTime(i.first_seen_at || i.opened_at)?.getTime() ?? 0, i }));
    return items.sort((a, b) => b.at - a.at);
  }, [data]);

  const causeOf = useMemo(() => {
    const m: Record<string, TIncident> = {};
    data?.incidents.forEach((i) => { if (i.cause_deployment) m[i.cause_deployment] = i; });
    return m;
  }, [data]);

  const select = "rounded border border-strong bg-panel px-2 py-1 text-[13px]";
  return (
    <div className="space-y-4">
      <PageHeader title="Timeline" sub="All deployments across providers in time order, with incidents on the same axis." />
      <div className="flex flex-wrap items-center gap-3" role="group" aria-label="Filters">
        <label className="flex items-center gap-1.5 text-[13px] text-muted">Service
          <select className={select} value={service} onChange={(e) => setService(e.target.value)}>
            <option value="">All</option>
            {services?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-[13px] text-muted">Provider
          <select className={select} value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="">All</option><option value="vercel">Vercel</option><option value="render">Render</option>
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-[13px] text-muted">Status
          <select className={select} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {["live", "superseded", "building", "queued", "failed", "cancelled"].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-[13px] text-muted">Window
          <select className={select} value={hours} onChange={(e) => setHours(e.target.value)}>
            <option value="1">1 hour</option><option value="6">6 hours</option><option value="24">24 hours</option><option value="168">7 days</option>
          </select>
        </label>
      </div>
      {error && <ErrorBox error={error} retry={reload} />}
      {loading && !data ? <Loading /> : data && (
        <>
          <Card title="Swimlanes">
            {data.deployments.length ? <Swimlanes deployments={data.deployments} incidents={data.incidents} /> : <Empty>No deployments in this window.</Empty>}
          </Card>
          <Card title={`${data.deployments.length} deployments · ${data.incidents.length} incidents`}>
            {rows.length === 0 ? <Empty>Nothing in this window.</Empty> : (
              <ol>
                {rows.map((r) => r.kind === "inc" ? (
                  <li key={`i${r.i.id}`} className="grid grid-cols-[88px_1fr] gap-3 border-b border-border bg-bad-bg/40 px-4 py-2">
                    <Time iso={r.i.first_seen_at || r.i.opened_at} mode="clock" />
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold uppercase text-bad">Incident</span>
                      <Link to={`/incidents/${r.i.id}`} className="font-medium">#{r.i.id} {r.i.title}</Link>
                      <Status value={r.i.status} />
                      {r.i.cause_deployment && <span className="text-[13px] text-muted">cause ({r.i.cause_status}): <DepLink id={r.i.cause_deployment} /></span>}
                      {r.i.resolved_at && <span className="text-[13px] text-muted">resolved {clock(r.i.resolved_at)}</span>}
                    </div>
                  </li>
                ) : (
                  <li key={r.d.id} className={`grid grid-cols-[88px_112px_64px_1fr_auto] items-center gap-3 border-b border-border px-4 py-2 last:border-0 ${causeOf[r.d.id] ? "outline outline-1 -outline-offset-1 outline-bad/50" : ""}`}>
                    <Time iso={r.d.created_at} mode="clock" />
                    <span className="truncate font-medium">{r.d.service_id}</span>
                    <Provider name={r.d.provider} />
                    <span className="min-w-0 truncate">
                      <Sha sha={r.d.commit_sha} /> <span>{r.d.commit_message}</span>
                      <span className="text-muted"> · {r.d.author || "unknown"}{r.d.trigger === "rollback" ? " · rollback" : ""}</span>
                    </span>
                    <span className="flex items-center gap-2">
                      {causeOf[r.d.id] && <Link to={`/incidents/${causeOf[r.d.id].id}`} className="text-xs font-medium text-bad">cause of #{causeOf[r.d.id].id}</Link>}
                      <span className="tabular text-xs text-muted">{duration(r.d.duration_s)}</span>
                      <Status value={r.d.status} title={`${r.d.provider} status: ${r.d.provider_status}`} />
                      <DepLink id={r.d.id}>open</DepLink>
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

const COLORS: Record<string, string> = {
  live: "var(--c-ok)", superseded: "var(--c-faint)", failed: "var(--c-bad)", building: "var(--c-info)",
  queued: "var(--c-faint)", cancelled: "var(--c-faint)",
};

function Swimlanes({ deployments, incidents }: { deployments: Deployment[]; incidents: TIncident[] }) {
  const nav = useNavigate();
  const lanes = Array.from(new Set(deployments.map((d) => d.service_id))).sort();
  const times = deployments.map((d) => parseTime(d.created_at)!.getTime());
  incidents.forEach((i) => times.push(parseTime(i.first_seen_at || i.opened_at)!.getTime()));
  const now = Date.now();
  const t0 = Math.min(...times) - 15_000;
  const t1 = Math.max(now, ...times) + 15_000;
  const W = 1000, left = 110, right = 20, laneH = 46, top = 24;
  const H = top + lanes.length * laneH + 22;
  const x = (t: number) => left + ((t - t0) / (t1 - t0)) * (W - left - right);
  const ticks = Array.from({ length: 6 }, (_, i) => t0 + ((t1 - t0) * i) / 5);
  const depPos: Record<string, [number, number]> = {};
  const showLabel: Record<string, boolean> = {};
  const lastLabel: Record<string, number> = {};
  deployments.forEach((d) => { depPos[d.id] = [x(parseTime(d.created_at)!.getTime()), top + lanes.indexOf(d.service_id) * laneH + laneH / 2]; });
  // Newest first wins a label; older markers too close to a labelled one stay unlabelled.
  [...deployments].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? "")).forEach((d) => {
    const px = depPos[d.id][0];
    const prev = lastLabel[d.service_id];
    showLabel[d.id] = prev === undefined || Math.abs(prev - px) > 52;
    if (showLabel[d.id]) lastLabel[d.service_id] = px;
  });
  return (
    <div className="overflow-x-auto px-2 py-2">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full min-w-[720px]" role="img"
           aria-label={`Deployments for ${lanes.join(", ")} with ${incidents.length} incident(s)`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={top - 6} y2={H - 18} stroke="var(--c-border)" />
            <text x={x(t)} y={H - 4} fontSize="11" textAnchor="middle" fill="var(--c-faint)">{clock(new Date(t).toISOString())}</text>
          </g>
        ))}
        {incidents.map((i) => {
          const a = x(parseTime(i.first_seen_at || i.opened_at)!.getTime());
          const b = x(i.resolved_at ? parseTime(i.resolved_at)!.getTime() : now);
          const cause = i.cause_deployment ? depPos[i.cause_deployment] : null;
          return (
            <g key={i.id} className="cursor-pointer" onClick={() => nav(`/incidents/${i.id}`)}>
              <rect x={a} y={top - 10} width={Math.max(3, b - a)} height={lanes.length * laneH + 8}
                    fill="var(--c-bad)" opacity="0.1" />
              <line x1={a} x2={a} y1={top - 10} y2={top + lanes.length * laneH - 2} stroke="var(--c-bad)" strokeWidth="1.5" />
              <text x={a + 4} y={top - 1} fontSize="11" fill="var(--c-bad)" fontWeight="600">
                #{i.id} {i.status === "resolved" ? "resolved" : "active"}
              </text>
              {cause && <path d={`M ${cause[0]} ${cause[1]} L ${a} ${cause[1]}`} stroke="var(--c-bad)" strokeDasharray="4 3" strokeWidth="1.5" fill="none" />}
            </g>
          );
        })}
        {lanes.map((lane, li) => (
          <g key={lane}>
            <text x={8} y={top + li * laneH + laneH / 2 + 4} fontSize="12.5" fill="var(--c-text)" fontWeight="500">{lane}</text>
            <line x1={left} x2={W - right} y1={top + li * laneH + laneH / 2} y2={top + li * laneH + laneH / 2} stroke="var(--c-border)" />
          </g>
        ))}
        {deployments.map((d) => {
          const [cx, cy] = depPos[d.id];
          const color = COLORS[d.status] ?? "var(--c-faint)";
          const isCause = incidents.some((i) => i.cause_deployment === d.id);
          return (
            <g key={d.id} className="cursor-pointer" onClick={() => nav(`/deployments/${d.id}`)}>
              <title>{`${d.service_id} ${d.commit_sha?.slice(0, 7)} ${d.status}: ${d.commit_message ?? ""}`}</title>
              {isCause && <circle cx={cx} cy={cy} r={10} fill="none" stroke="var(--c-bad)" strokeWidth="2" />}
              {d.status === "failed"
                ? <path d={`M ${cx - 5} ${cy - 5} L ${cx + 5} ${cy + 5} M ${cx + 5} ${cy - 5} L ${cx - 5} ${cy + 5}`} stroke={color} strokeWidth="2.5" />
                : <circle cx={cx} cy={cy} r={d.status === "live" ? 6 : 4.5} fill={d.status === "live" ? color : "var(--c-panel)"} stroke={color} strokeWidth="2" />}
              {showLabel[d.id] && <text x={cx} y={cy + 19} fontSize="10" textAnchor="middle" fill="var(--c-muted)" fontFamily="var(--font-mono)">{d.commit_sha?.slice(0, 7)}</text>}
            </g>
          );
        })}
      </svg>
      <div className="flex flex-wrap gap-4 px-2 pb-1 text-xs text-muted">
        <span>● filled: live</span><span>○ hollow: superseded or in progress</span><span>✕ failed</span>
        <span className="text-bad">shaded band: incident (ring marks its cause)</span>
      </div>
    </div>
  );
}
