import { useState } from "react";
import { postJSON } from "../api";
import { Button, Card, ErrorBox, Loading, Mono, PageHeader, Status, Tag, Time, providerName } from "../components/ui";
import { useApi } from "../live";

const ENV: Record<string, string[]> = {
  vercel: ["VERCEL_MODE", "VERCEL_TOKEN", "VERCEL_TEAM_ID", "VERCEL_PROJECT_IDS"],
  render: ["RENDER_MODE", "RENDER_API_KEY", "RENDER_OWNER_ID", "RENDER_SERVICE_IDS"],
  github: ["GITHUB_MODE", "GITHUB_TOKEN", "GITHUB_REPO"],
};

export default function Connections() {
  const { data, error, loading, reload } = useApi<any>("/api/connections", ["deployment"]);
  const [test, setTest] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const runTest = async () => { setBusy(true); try { setTest(await postJSON("/api/connections/test")); reload(); } finally { setBusy(false); } };
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} retry={reload} />;
  return (
    <div className="space-y-4">
      <PageHeader title="Connections" sub={<>Mode and status per provider. Keys are set in <Mono>.env</Mono>, never in the UI, and are never shown.</>}
        right={<Button onClick={runTest} disabled={busy}>{busy ? "Testing…" : "Test connections"}</Button>} />
      <Card>
        <table className="w-full text-left text-[13.5px]">
          <thead className="text-xs text-muted"><tr className="border-b border-border">
            <th className="px-4 py-2 font-medium">Provider</th><th className="px-2 py-2 font-medium">Mode</th>
            <th className="px-2 py-2 font-medium">Key</th><th className="px-2 py-2 font-medium">Status</th>
            <th className="px-2 py-2 font-medium">Write actions</th><th className="px-4 py-2 font-medium">Settings</th></tr></thead>
          <tbody>
            {data.providers.map((p: any) => (
              <tr key={p.provider} className="border-b border-border align-top last:border-0">
                <td className="px-4 py-2.5 font-medium">{providerName(p.provider)}</td>
                <td className="px-2 py-2.5">{p.mode === "sim" ? <Tag tone="warn">simulated</Tag> : <Tag tone="info">real</Tag>}</td>
                <td className="px-2 py-2.5">{p.key_present ? "present" : <span className="text-muted">not set{p.mode === "sim" ? " (not needed)" : ""}</span>}</td>
                <td className="px-2 py-2.5">
                  {p.ok === false ? <Status value="failed" label="Error" /> : p.ok ? <Status value="healthy" label="Connected" /> : <Status value="unknown" label="Not checked" />}
                  {p.error && <div className="mt-1 max-w-xs text-xs text-bad">{p.error}</div>}
                  {test?.[p.provider] && <div className="mt-1 text-xs text-muted">test: {test[p.provider].ok ? "ok" : test[p.provider].error}</div>}
                  {p.checked_at && <div className="text-xs text-faint">checked <Time iso={p.checked_at} mode="ago" /></div>}
                </td>
                <td className="px-2 py-2.5 text-muted">{p.writes}</td>
                <td className="px-4 py-2.5">{ENV[p.provider].map((e) => <div key={e}><Mono className="text-muted">{e}</Mono></div>)}</td>
              </tr>
            ))}
            <tr>
              <td className="px-4 py-2.5 font-medium">LLM</td>
              <td className="px-2 py-2.5">{data.llm.configured ? <Tag tone="info">{data.llm.model}</Tag> : <Tag>off</Tag>}</td>
              <td className="px-2 py-2.5">{data.llm.configured ? "present" : <span className="text-muted">not set</span>}</td>
              <td className="px-2 py-2.5">Investigations use the <b>{data.llm.engine}</b> engine{data.llm.configured ? "; rules engine is the labelled fallback" : ""}.</td>
              <td className="px-2 py-2.5 text-muted">read-only tools only</td>
              <td className="px-4 py-2.5"><Mono className="text-muted">LLM_API_KEY</Mono><br /><Mono className="text-muted">LLM_MODEL</Mono></td>
            </tr>
          </tbody>
        </table>
      </Card>
      <div className="text-[13px] text-muted">
        Real write actions are <b>{data.allow_real_actions ? "enabled" : "disabled"}</b> (<Mono>ALLOW_REAL_ACTIONS={String(data.allow_real_actions)}</Mono>).
        {data.simulated && <> Simulator: <Mono>{data.sim_url}</Mono>.</>} See <Mono>NEEDS_FROM_ME.md</Mono> for what each key needs.
      </div>
    </div>
  );
}
