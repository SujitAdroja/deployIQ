import { Link } from "react-router-dom";
import type { Deployment, Incident, Service } from "../api";
import { Card, DepLink, Empty, ErrorBox, Loading, PageHeader, Provider, Sha, Status, Tag, Time, providerName } from "../components/ui";
import { useApi } from "../live";

interface OverviewData {
  services: Service[];
  active_incidents: Incident[];
  recent_resolved: Incident[];
  recent_deployments: Deployment[];
  connections: any;
}

export default function Overview() {
  const { data, error, loading, reload } = useApi<OverviewData>("/api/overview", ["*"]);
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} retry={reload} />;
  if (!data) return null;
  return (
    <div className="space-y-4">
      <PageHeader title="Overview" sub="Every deployment across providers, and what is actually working." />
      {data.active_incidents.length > 0 ? (
        data.active_incidents.map((inc) => <ActiveIncident key={inc.id} inc={inc} />)
      ) : (
        <div className="rounded-md border border-border bg-panel px-4 py-3 text-muted">
          No active incidents.
          {data.recent_resolved[0] && (
            <> Last resolved: <Link to={`/incidents/${data.recent_resolved[0].id}`}>#{data.recent_resolved[0].id} {data.recent_resolved[0].title}</Link> (<Time iso={data.recent_resolved[0].resolved_at} mode="ago" />).</>
          )}
        </div>
      )}

      <Card title="Services">
        {data.services.length === 0 ? <Empty>No services yet. Check <Link to="/connections">Connections</Link>.</Empty> : (
          <table className="w-full text-left">
            <thead className="text-xs text-muted">
              <tr className="border-b border-border">
                <th className="px-4 py-2 font-medium">Service</th>
                <th className="px-2 py-2 font-medium">Provider says</th>
                <th className="px-2 py-2 font-medium">App health</th>
                <th className="px-2 py-2 font-medium">Serving</th>
                <th className="px-2 py-2 font-medium">Auto-deploy</th>
                <th className="px-4 py-2 font-medium">URL</th>
              </tr>
            </thead>
            <tbody>
              {data.services.map((s) => {
                const live = s.health.live_deployment;
                return (
                  <tr key={s.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2.5"><span className="font-medium">{s.name}</span> <Provider name={s.provider} /></td>
                    <td className="px-2 py-2.5"><Status value={s.health.provider_status} label={`${providerName(s.provider)}: ${s.health.provider_status_raw ?? s.health.provider_status}`} /></td>
                    <td className="px-2 py-2.5">
                      <Status value={s.health.app_health} />
                      {s.health.recent_errors > 0 && <span className="ml-2 text-xs text-muted">{s.health.recent_errors} errors / 2 min</span>}
                    </td>
                    <td className="px-2 py-2.5">{live ? <><Sha sha={live.commit_sha} /> <span className="text-muted">{live.commit_message}</span></> : <span className="text-bad">nothing live</span>}</td>
                    <td className="px-2 py-2.5">{s.auto_deploy == null ? <span className="text-faint">n/a</span> : s.auto_deploy ? "On" : <Tag tone="warn">Paused</Tag>}</td>
                    <td className="px-4 py-2.5 font-mono text-[12.5px] text-muted">{s.url}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <Card title="Recent deployments" actions={<Link to="/timeline" className="text-[13px]">Timeline</Link>}>
          {data.recent_deployments.length === 0 ? <Empty>No deployments yet.</Empty> : (
            <ul>
              {data.recent_deployments.map((d) => (
                <li key={d.id} className="grid grid-cols-[88px_110px_1fr_auto] items-center gap-2 border-b border-border px-4 py-2 last:border-0">
                  <Time iso={d.created_at} mode="clock" />
                  <span className="truncate"><span className="font-medium">{d.service_id}</span></span>
                  <span className="min-w-0 truncate"><Sha sha={d.commit_sha} /> <span className="text-muted">{d.commit_message}</span></span>
                  <span className="flex items-center gap-2"><Status value={d.status} /><DepLink id={d.id}>details</DepLink></span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Providers" actions={<Link to="/connections" className="text-[13px]">Connections</Link>}>
          <ul>
            {data.connections.providers.map((p: any) => (
              <li key={p.provider} className="flex items-center justify-between border-b border-border px-4 py-2 last:border-0">
                <span>{providerName(p.provider)} <span className="text-xs text-faint">{p.mode === "sim" ? "simulated" : "real"}</span></span>
                {p.ok === false ? <Status value="failed" label="Error" title={p.error} /> : p.ok ? <Status value="healthy" label="Connected" /> : <Status value="unknown" label="Not checked" />}
              </li>
            ))}
            <li className="flex items-center justify-between px-4 py-2">
              <span>Investigation engine</span>
              <span className="text-muted">{data.connections.llm.configured ? "LLM" : "Rules"}</span>
            </li>
          </ul>
        </Card>
      </div>
    </div>
  );
}

function ActiveIncident({ inc }: { inc: Incident }) {
  const { data } = useApi<any>(`/api/incidents/${inc.id}`, ["incident", "investigation", "action", "investigation_step"]);
  const inv = data?.investigations?.[0];
  const res = inv?.result;
  const proposed = (data?.actions ?? []).filter((a: any) => a.status === "proposed").length;
  return (
    <Link to={`/incidents/${inc.id}`} className="block rounded-md border border-bad/40 bg-panel px-4 py-3 hover:no-underline hover:border-bad">
      <div className="flex flex-wrap items-center gap-2 text-text">
        <span className="text-xs font-semibold uppercase tracking-wide text-bad">Active incident #{inc.id}</span>
        <Status value={inc.status} />
        <Status value={inc.impact} />
        <span className="text-xs text-muted">opened <Time iso={inc.opened_at} mode="ago" /> · {inc.error_count} {inc.kind === "failed_deploy" ? "failed deploy(s)" : "errors"}</span>
      </div>
      <div className="mt-1 font-medium text-text">{inc.title}</div>
      {res ? (
        <div className="mt-1 text-[13.5px] text-muted">
          <Status value={res.status} /> {res.summary.length > 260 ? res.summary.slice(0, 260) + "…" : res.summary}
        </div>
      ) : (
        <div className="mt-1 text-[13.5px] text-muted">{inv?.status === "running" ? "Investigating…" : "Waiting for investigation"}</div>
      )}
      {proposed > 0 && <div className="mt-2 text-[13px] font-medium text-accent">{proposed} proposed action(s) waiting for approval →</div>}
    </Link>
  );
}
