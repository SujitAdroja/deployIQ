import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { postJSON } from "../api";
import { Button, Card, ErrorBox, Loading, Mono, PageHeader, Sha, Status, Tag, Time } from "../components/ui";
import { useApi } from "../live";

export default function Demo() {
  const { data, error, loading, reload } = useApi<any>("/api/demo/status", ["*"]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  // Simulator progress is not pushed over the event stream, so poll while this page is open.
  useEffect(() => { const id = window.setInterval(reload, 2000); return () => window.clearInterval(id); }, [reload]);
  const run = async (label: string, fn: () => Promise<any>) => {
    setBusy(label); setErr(null);
    try { await fn(); reload(); } catch (e: any) { setErr(e.message); } finally { setBusy(null); }
  };
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} retry={reload} />;
  const sim = data.simulator;
  const resetting = data.deployiq.resetting || sim?.resetting;
  const scenarioRunning = sim?.scenario?.state === "running";
  const web = sim?.services.find((s: any) => s.provider === "vercel");
  return (
    <div className="space-y-4">
      <PageHeader title="Demo controls" sub="Everything here acts on the local simulator: real processes and a real git repo, no cloud accounts."
        right={<>
          {web && <a href={web.public_url} target="_blank" rel="noreferrer" className="rounded border border-strong px-3 py-1.5 text-[13px] hover:no-underline">Open the shop ↗</a>}
          <Button kind="danger" onClick={() => run("reset", () => postJSON("/api/demo/reset"))} disabled={!!busy || resetting}>
            {resetting ? "Resetting…" : "Reset everything"}</Button>
        </>} />
      {data.error && <ErrorBox error={data.error} retry={reload} />}
      {err && <ErrorBox error={err} />}
      {data.deployiq.message && <div className="text-[13px] text-muted" role="status">{data.deployiq.message}</div>}
      {sim && (
        <>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {sim.scenarios.map((s: any) => (
              <Card key={s.id} title={`Scenario ${s.id}`}>
                <div className="flex h-full flex-col gap-2 px-4 py-3">
                  <div className="font-medium">{s.title}</div>
                  <div className="text-[13px] text-muted">Expected: {s.expect}</div>
                  <Button kind="primary" className="mt-auto self-start" disabled={!!busy || resetting || scenarioRunning}
                          onClick={() => run(s.id, () => postJSON(`/api/demo/scenarios/${s.id}`))}>Run {s.id}</Button>
                </div>
              </Card>
            ))}
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Current scenario" actions={sim.scenario && <Status value={sim.scenario.state === "running" ? "running" : sim.scenario.state === "done" ? "succeeded" : "failed"} label={sim.scenario.state} />}>
              {!sim.scenario ? <div className="px-4 py-3 text-muted">None run since the last reset.</div> : (
                <ol className="px-4 py-2 text-[13px]">
                  <li className="pb-1 font-medium">{sim.scenario.id}: {sim.scenario.title}</li>
                  {sim.scenario.steps.map((s: any, i: number) => <li key={i} className="flex gap-2"><Time iso={s.at} mode="clock" /><span>{s.text}</span></li>)}
                </ol>
              )}
              <div className="border-t border-border px-4 py-2 text-[13px]">Then watch <Link to="/">Overview</Link> and <Link to="/incidents">Incidents</Link>.</div>
            </Card>
            <Card title="Simulated services">
              <table className="w-full text-left text-[13px]">
                <tbody>
                  {sim.services.map((s: any) => (
                    <tr key={s.id} className="border-b border-border last:border-0">
                      <td className="px-4 py-2 font-medium">{s.name} <Tag>{s.provider}</Tag></td>
                      <td className="px-2 py-2">{s.serving ? <Status value="live" label="serving" /> : <Status value="down" label="not serving" />}</td>
                      <td className="px-2 py-2"><Sha sha={s.live_commit} /></td>
                      <td className="px-2 py-2">auto-deploy {s.auto_deploy ? "on" : <Tag tone="warn">off</Tag>}</td>
                      <td className="px-4 py-2"><a href={s.public_url} target="_blank" rel="noreferrer"><Mono>{s.public_url}</Mono></a></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Generated traffic" actions={<Button onClick={() => run("traffic", () => postJSON("/api/demo/traffic", { sessions: 3 }))} disabled={!!busy}>{busy === "traffic" ? "Running…" : "Send 3 checkouts"}</Button>}>
              {sim.traffic ? (
                <div className="px-4 py-3 text-[13px]">
                  <div>{sim.traffic.source} · <Time iso={sim.traffic.at} mode="ago" />: <b>{sim.traffic.passed ?? 0}</b> checkouts succeeded, <b>{sim.traffic.failed ?? 0}</b> failed.</div>
                  <div className="mt-1 text-xs text-muted">Headless Chrome sessions against the shop, labelled <Mono>traffic=generated</Mono>.</div>
                  {sim.traffic.error && <div className="text-bad">{sim.traffic.error}</div>}
                </div>
              ) : <div className="px-4 py-3 text-muted">No traffic sent yet.</div>}
            </Card>
            <EnvForm />
          </div>
          <Card title="Simulator activity">
            <ol className="max-h-64 overflow-auto px-4 py-2 font-mono text-[12px]">
              {[...sim.activity].reverse().map((a: any, i: number) => <li key={i} className="flex gap-3"><Time iso={a.at} mode="clock" /><span>{a.text}</span></li>)}
            </ol>
          </Card>
        </>
      )}
    </div>
  );
}

function EnvForm() {
  const [name, setName] = useState("TAX_SERVICE_URL");
  const [value, setValue] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const submit = async () => {
    setMsg(null); setErr(null);
    try { await postJSON("/api/demo/env", { service: "shop-api", name, value }); setMsg(`${name} set on shop-api. The value was sent to the simulator only.`); setValue(""); }
    catch (e: any) { setErr(e.message); }
  };
  return (
    <Card title="Simulated Render dashboard: set a variable">
      <form className="space-y-2 px-4 py-3 text-[13px]" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="text-muted">Stands in for the provider's own settings page (used in scenario B). DeployIQ never stores the value.</div>
        <div className="flex flex-wrap items-end gap-2">
          <label className="flex flex-col gap-1">Name<input value={name} onChange={(e) => setName(e.target.value.toUpperCase())} className="rounded border border-strong bg-panel px-2 py-1 font-mono" /></label>
          <label className="flex flex-col gap-1">Value<input value={value} onChange={(e) => setValue(e.target.value)} type="password" autoComplete="off" placeholder="e.g. https://tax.internal" className="rounded border border-strong bg-panel px-2 py-1" /></label>
          <Button type="submit" disabled={!name || !value}>Set on shop-api</Button>
        </div>
        {msg && <div className="text-ok" role="status">{msg}</div>}
        {err && <div className="text-bad" role="alert">{err}</div>}
      </form>
    </Card>
  );
}
