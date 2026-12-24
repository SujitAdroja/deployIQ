import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { postJSON, type Action, type EvidenceItem, type Investigation } from "../api";
import { Diff } from "../components/Diff";
import { Button, Card, DepLink, Empty, ErrorBox, Loading, Mono, PageHeader, Provider, Rich, Sha, Status, Tag, Time, providerName } from "../components/ui";
import { useApi } from "../live";

export default function IncidentPage() {
  const { id = "" } = useParams();
  const { data, error, loading, reload } = useApi<any>(`/api/incidents/${id}`,
    ["incident", "investigation", "investigation_step", "action", "error_event", "deployment"]);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} retry={reload} />;
  if (!data) return null;
  const inc = data.incident;
  const inv: Investigation | undefined = data.investigations[0];
  const reinvestigate = async () => {
    setBusy(true); setActionError(null);
    try { await postJSON(`/api/incidents/${inc.id}/reinvestigate`); } catch (e: any) { setActionError(e.message); }
    finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <PageHeader
        title={<span>Incident #{inc.id}</span>}
        sub={
          <span className="flex flex-wrap items-center gap-2">
            <Status value={inc.status} /><Status value={inc.impact} />
            <span>opened <Time iso={inc.opened_at} /></span>
            {inc.resolved_at && <span>· resolved <Time iso={inc.resolved_at} mode="clock" /></span>}
          </span>}
        right={<Button onClick={reinvestigate} disabled={busy || inv?.status === "running" || inv?.status === "queued"}>Re-investigate</Button>} />
      {actionError && <ErrorBox error={actionError} />}
      <div className="text-[15px] font-medium">{inc.title}</div>
      {inc.status === "resolved" && inc.resolution && (
        <div className="rounded border border-ok/40 bg-ok-bg px-3 py-2 text-ok" role="status"><span className="font-semibold">Resolved.</span> {inc.resolution}</div>
      )}
      {inc.impact === "blocked_release" && inc.status !== "resolved" && (
        <div className="rounded border border-warn/40 bg-warn-bg px-3 py-2 text-warn" role="note">
          <span className="font-semibold">Blocked release, not an outage.</span> The new version failed to start, so the provider kept the previous version serving. Users are not affected; the change cannot ship until this is fixed.
        </div>
      )}
      <Broken data={data} />
      <div className="grid gap-4 xl:grid-cols-[1.45fr_1fr]">
        <div className="min-w-0 space-y-4">
          <Cause inv={inv} incident={inc} part="summary" />
          <Actions actions={data.actions} />
          <Cause inv={inv} incident={inc} part="evidence" />
        </div>
        <div className="min-w-0 space-y-4">
          <Steps inv={inv} />
          {inv?.result?.verify?.length ? (
            <Card title="How to check the fix worked">
              <ul className="list-disc space-y-1 py-3 pl-8 pr-4">{inv.result.verify.map((v, i) => <li key={i}>{v}</li>)}</ul>
            </Card>
          ) : null}
        </div>
      </div>
      <Events events={data.events} traffic={data.traffic_kinds} />
      <details className="rounded-md border border-border bg-panel">
        <summary className="cursor-pointer px-4 py-2.5 text-[13px] font-semibold uppercase tracking-wide text-muted">Audit log ({data.audit.length})</summary>
        <ol className="border-t border-border font-mono text-[12px]">
          {data.audit.map((a: any, i: number) => (
            <li key={i} className="grid grid-cols-[80px_90px_200px_1fr] gap-2 border-b border-border px-4 py-1 last:border-0">
              <Time iso={a.at} mode="clock" /><span>{a.actor}</span><span>{a.action}</span>
              <span className="truncate text-muted" title={JSON.stringify(a.detail)}>{a.entity} {JSON.stringify(a.detail)}</span>
            </li>
          ))}
        </ol>
      </details>
    </div>
  );
}

function Broken({ data }: { data: any }) {
  const inc = data.incident;
  const ev = data.events[0];
  const services = Object.values<any>(data.services);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="What is broken">
        <div className="space-y-2 px-4 py-3">
          {inc.kind === "browser_errors" && ev ? (
            <>
              <div><Mono className="text-bad">{ev.message}</Mono></div>
              <div className="text-[13px] text-muted">
                {inc.error_count} browser errors on page <Mono>{ev.page}</Mono>,
                {ev.top_frame && <> thrown in <Mono>{ev.top_frame.function}</Mono> at <Mono>{ev.top_frame.path}:{ev.top_frame.line}</Mono>,</>} release <Sha sha={ev.release} />.
                {data.traffic_kinds.generated ? <> <Tag tone="warn">{data.traffic_kinds.generated} from generated traffic</Tag></> : null}
              </div>
              {ev.recent_calls?.length > 0 && (
                <div className="text-[13px]"><span className="text-muted">API calls just before the error: </span>
                  {ev.recent_calls.map((c: any, i: number) => <Mono key={i} className="mr-2">{c.method} {c.host}{c.path} → {c.status}</Mono>)}
                </div>
              )}
            </>
          ) : inc.kind === "failed_deploy" ? (
            <div className="text-[13.5px]">Deployment <DepLink id={inc.deployment_id} /> failed. <Link to={`/deployments/${inc.deployment_id}?tab=logs`}>Open its logs</Link>.</div>
          ) : <Empty>No error details.</Empty>}
        </div>
      </Card>
      <Card title="Provider status vs actual app health">
        <table className="w-full text-left text-[13.5px]">
          <thead className="text-xs text-muted"><tr className="border-b border-border">
            <th className="px-4 py-2 font-medium">Service</th><th className="px-2 py-2 font-medium">Provider says</th>
            <th className="px-2 py-2 font-medium">What users get</th><th className="px-4 py-2 font-medium">Serving</th></tr></thead>
          <tbody>
            {services.map((s) => (
              <tr key={s.id} className="border-b border-border last:border-0">
                <td className="px-4 py-2"><span className="font-medium">{s.name}</span> <Provider name={s.provider} /></td>
                <td className="px-2 py-2"><Status value={s.health.provider_status} label={`${providerName(s.provider)}: ${s.health.provider_status_raw ?? s.health.provider_status}`} /></td>
                <td className="px-2 py-2"><Status value={s.health.app_health} />{s.health.recent_errors > 0 && <span className="ml-1 text-xs text-muted">{s.health.recent_errors}/2 min</span>}</td>
                <td className="px-4 py-2"><Sha sha={s.health.live_deployment?.commit_sha} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function evidenceLink(e: EvidenceItem, inv: Investigation): string | null {
  const q = encodeURIComponent(e.quote);
  if (e.type === "log") return `/deployments/${encodeURIComponent(e.ref.split(":")[0])}?tab=logs&q=${q}`;
  if (e.type === "deployment") return `/deployments/${encodeURIComponent(e.ref)}`;
  if (e.type === "diff" && inv.result?.cause_deployment) return `/deployments/${encodeURIComponent(inv.result.cause_deployment)}?tab=diff&find=${q}`;
  if (e.type === "error") return "#events";
  return null;
}

const TYPE_LABEL: Record<string, string> = { log: "Log", diff: "Diff", deployment: "Deployment", error: "Browser error", config: "Config" };

function Cause({ inv, incident, part }: { inv?: Investigation; incident: any; part: "summary" | "evidence" }) {
  if (part === "evidence" && inv?.status !== "done") return null;
  if (!inv) return <Card title="Cause"><Empty>No investigation yet.</Empty></Card>;
  const engine = inv.engine ?? (inv.status === "queued" ? "queued" : "starting");
  if (inv.status !== "done") {
    return (
      <Card title="Cause" actions={<Tag>engine: {engine}</Tag>}>
        {inv.status === "failed" ? <ErrorBox error={`Investigation failed: ${inv.error}`} /> :
          <div className="px-4 py-4 text-muted" role="status">Investigating. Steps appear on the right as they run.</div>}
      </Card>
    );
  }
  const r = inv.result!;
  const rejected = inv.verification?.rejected ?? [];
  if (part === "evidence") return (
    <Card title="Evidence and what was ruled out">
      <div>
        <h3 className="px-4 pt-3 text-xs font-semibold uppercase tracking-wide text-muted">Evidence ({inv.evidence.length} verified against stored data)</h3>
        <ul className="divide-y divide-border">
          {inv.evidence.map((e) => {
            const href = evidenceLink(e, inv);
            return (
              <li key={e.id} className="grid grid-cols-[96px_1fr] gap-3 px-4 py-2.5">
                <div><Tag>{TYPE_LABEL[e.type] ?? e.type}</Tag>{e.supports_cause && <div className="mt-1 text-[11px] text-faint">supports cause</div>}</div>
                <div className="min-w-0">
                  <div className="overflow-x-auto rounded bg-panel2 px-2 py-1 font-mono text-[12.5px] whitespace-pre-wrap break-words">{e.quote}</div>
                  <div className="mt-1 text-[13px] text-muted"><Rich text={e.why} /></div>
                  <div className="mt-0.5 flex flex-wrap gap-3 text-xs">
                    <span className="text-ok">✓ quote matched</span>
                    <span className="font-mono text-faint">{e.ref}</span>
                    {href && (href.startsWith("#") ? <a href={href}>Show events</a> : <Link to={href}>Open {e.type === "log" ? "log line" : e.type === "diff" ? "diff line" : "deployment"}</Link>)}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
        {rejected.length > 0 && (
          <details className="border-t border-border px-4 py-2 text-[13px]">
            <summary className="cursor-pointer text-warn">{rejected.length} evidence item(s) dropped: they did not match stored data</summary>
            <ul className="mt-1 space-y-1">{rejected.map((x: any, i: number) => <li key={i}><Tag>{x.type}</Tag> <Mono>{x.ref}</Mono>: “{x.quote}” <span className="text-muted">({x.reason})</span></li>)}</ul>
          </details>
        )}
      </div>
      {r.ruled_out.length > 0 && (
        <div className="border-t border-border">
          <h3 className="px-4 pt-3 text-xs font-semibold uppercase tracking-wide text-muted">Ruled out ({r.ruled_out.length})</h3>
          <ul className="divide-y divide-border">
            {r.ruled_out.map((x) => (
              <li key={x.deployment} className="grid grid-cols-[230px_1fr] gap-3 px-4 py-2 text-[13px]">
                <DepLink id={x.deployment} /><span className="text-muted"><Rich text={x.why} /></span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
  return (
    <Card title="Cause" actions={<>
      <Status value={r.status} /><Tag>confidence: {r.confidence}</Tag>
      <Tag title={inv.fallback_reason ?? undefined} tone={inv.engine?.includes("fallback") ? "warn" : "neutral"}>engine: {inv.engine}</Tag>
    </>}>
      <div className="space-y-3 px-4 py-3">
        <p className="text-[14.5px] leading-relaxed"><Rich text={r.summary} /></p>
        {r.cause_deployment && (
          <div className="flex flex-wrap items-center gap-2 text-[13.5px]">
            <span className="text-muted">Cause:</span><span className="font-medium">{r.cause_service}</span>
            <DepLink id={r.cause_deployment} /><Sha sha={r.cause_commit} />
            <Link to={`/deployments/${encodeURIComponent(r.cause_deployment)}?tab=diff`}>View diff</Link>
            <Link to={`/map?incident=${incident.id}`}>Show on service map</Link>
          </div>
        )}
        {inv.fallback_reason && <div className="text-xs text-warn">LLM failed ({inv.fallback_reason}); this result comes from the rules engine.</div>}
        {inv.verification?.notes?.map((n: string, i: number) => <div key={i} className="text-xs text-warn">Evidence check: {n}</div>)}
      </div>
    </Card>
  );
}

function Steps({ inv }: { inv?: Investigation }) {
  const end = useRef<HTMLLIElement | null>(null);
  const running = inv?.status === "running" || inv?.status === "queued";
  useEffect(() => { if (running) end.current?.scrollIntoView({ block: "nearest" }); }, [inv?.steps.length, running]);
  return (
    <Card title="Investigation steps" actions={running ? <Status value="running" label="Running" /> : inv ? <Tag>{inv.steps.length} steps</Tag> : null}>
      {!inv || inv.steps.length === 0 ? <Empty>{running ? "Starting…" : "No steps."}</Empty> : (
        <ol className="max-h-[520px] overflow-auto py-1" aria-live="polite">
          {inv.steps.map((s) => (
            <li key={s.seq} className="grid grid-cols-[24px_1fr] gap-2 px-4 py-1.5 text-[13px]">
              <span className="tabular text-right text-faint">{s.seq}</span>
              {s.tool ? (
                <details>
                  <summary className="cursor-pointer"><Mono className="text-accent">{s.tool}</Mono> <span className="text-muted">{s.summary}</span>
                    {s.duration_ms != null && <span className="text-xs text-faint"> · {s.duration_ms} ms</span>}</summary>
                  <pre className="mt-1 max-h-56 overflow-auto rounded bg-panel2 p-2 font-mono text-[11.5px]">{JSON.stringify({ args: s.args, output: s.output }, null, 2)}</pre>
                </details>
              ) : <span className="italic text-muted"><Rich text={s.summary} /></span>}
            </li>
          ))}
          <li ref={end} />
        </ol>
      )}
      <div className="border-t border-border px-4 py-1.5 text-xs text-faint">Read-only tools. The investigator proposes actions; it cannot run them.</div>
    </Card>
  );
}

function Actions({ actions }: { actions: Action[] }) {
  const [reviewing, setReviewing] = useState<Action | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const reject = async (a: Action) => {
    try { await postJSON(`/api/actions/${a.id}/reject`); } catch (e: any) { setErr(e.message); }
  };
  return (
    <Card title="Proposed actions">
      {err && <ErrorBox error={err} />}
      {actions.length === 0 ? <Empty>No actions proposed.</Empty> : (
        <ul className="divide-y divide-border">
          {actions.map((a) => (
            <li key={a.id} className="space-y-2 px-4 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2"><Tag>{a.type.replace("_", " ")}</Tag><span className="font-medium"><Rich text={a.title} /></span></div>
                <Status value={a.status} />
              </div>
              <div className="text-[13px] text-muted"><Rich text={a.why} /> <span className="text-faint">Risk: {a.risk}</span></div>
              {a.status === "proposed" && (
                <div className="flex gap-2">
                  <Button kind="primary" onClick={() => setReviewing(a)}>Review and approve</Button>
                  <Button kind="ghost" onClick={() => reject(a)}>Reject</Button>
                </div>
              )}
              <ActionResult a={a} />
            </li>
          ))}
        </ul>
      )}
      {reviewing && <ApproveDialog action={reviewing} onClose={() => setReviewing(null)} />}
    </Card>
  );
}

function ActionResult({ a }: { a: Action }) {
  const r = a.result;
  if (!r && !a.error) return null;
  return (
    <div className="space-y-2 rounded border border-border bg-panel2 px-3 py-2 text-[13px]">
      {r?.progress?.length > 0 && (
        <ol className="space-y-0.5">{r!.progress.map((p: string, i: number) => <li key={i}><span className="text-faint">{i + 1}.</span> {p}</li>)}</ol>
      )}
      {a.error && <div className="text-bad" role="alert">{a.error}</div>}
      {r?.check && (
        <div>
          <span className="font-medium">{r.check.name}:</span> {r.check.passed ? <Status value="succeeded" label="Passed" /> : <Status value="failed" label="Failed" />} {r.check.summary}
          {r.check.sessions?.length > 0 && <span className="text-muted"> (totals shown: {r.check.sessions.map((s: any) => s.total_text || "none").join(", ")})</span>}
        </div>
      )}
      {r?.pr && (
        <div className="space-y-1">
          <div>Pull request <span className="font-medium">#{r.pr.number}</span> on branch <Mono>{r.pr.branch}</Mono>, commit <Sha sha={r.pr.head_sha} />. Not merged.</div>
          {r.checks?.map((c: any, i: number) => (
            <details key={i}>
              <summary className="cursor-pointer">Tests <Mono>{c.name}</Mono>: {c.conclusion === "success" ? <Status value="succeeded" label="Passed" /> : <Status value="failed" label={c.conclusion || c.status} />} {c.summary}</summary>
              <pre className="mt-1 max-h-48 overflow-auto rounded bg-panel p-2 font-mono text-[11.5px]">{c.text}</pre>
            </details>
          ))}
          <Diff files={r.pr.files} />
        </div>
      )}
    </div>
  );
}

function ApproveDialog({ action: a, onClose }: { action: Action; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  const approve = async () => {
    setBusy(true); setErr(null);
    try { await postJSON(`/api/actions/${a.id}/approve`, { target_hash: a.target_hash }); onClose(); }
    catch (e: any) { setErr(e.message); setBusy(false); }
  };
  const t = a.target;
  return (
    <dialog ref={ref} onClose={onClose} aria-labelledby="approve-title"
      className="m-auto w-[min(760px,94vw)] rounded-md border border-border bg-panel p-0 text-text shadow-xl">
      <div className="border-b border-border px-5 py-3">
        <h2 id="approve-title" className="text-base font-semibold">Approve: <Rich text={a.title} /></h2>
        <div className="text-[13px] text-muted">Approval applies to this exact action and target only. It runs once.</div>
      </div>
      <div className="max-h-[62vh] space-y-3 overflow-auto px-5 py-4 text-[13.5px]">
        {a.type === "rollback" && (
          <table className="w-full text-left">
            <tbody className="[&_td]:py-1 [&_th]:py-1 [&_th]:pr-4 [&_th]:font-normal [&_th]:text-muted">
              <tr><th>Service</th><td><span className="font-medium">{t.service_name}</span> <Provider name={t.provider} /> {t.mode === "sim" && <Tag tone="warn">simulated</Tag>}</td></tr>
              <tr><th>Current version</th><td><Mono>{t.current_deployment}</Mono> <Sha sha={t.current_commit} /> {t.current_message}</td></tr>
              <tr><th>Target version</th><td><Mono>{t.target_deployment}</Mono> <Sha sha={t.target_commit} /> {t.target_message}</td></tr>
            </tbody>
          </table>
        )}
        {a.type === "set_env_var" && (
          <div>Service <span className="font-medium">{t.service_name}</span> <Provider name={t.provider} />, variable <Mono>{t.name}</Mono>. DeployIQ never sees or sets the value.</div>
        )}
        {a.type === "pull_request" && (
          <div className="space-y-2">
            <div>Repository <Mono>{t.repo}</Mono>, base <Mono>{t.base}</Mono>, files {t.files.map((f: string) => <Mono key={f}>{f} </Mono>)} {t.mode === "sim" && <Tag tone="warn">simulated GitHub</Tag>}</div>
            <div className="rounded border border-border"><Diff files={[{ filename: t.files[0], patch: (a.params.preview || "").split("\n").slice(2).join("\n") }]} /></div>
          </div>
        )}
        <div>
          <div className="font-medium">Side effects</div>
          <ul className="mt-1 list-disc space-y-1 pl-5">{a.side_effects.map((s, i) => <li key={i}>{s}</li>)}</ul>
        </div>
        <div><span className="font-medium">Why:</span> <Rich text={a.why} /></div>
        <div><span className="font-medium">Risk:</span> {a.risk}</div>
        {err && <div role="alert" className="text-bad">{err}</div>}
      </div>
      <div className="flex justify-end gap-2 border-t border-border px-5 py-3">
        <Button onClick={() => ref.current?.close()}>Cancel</Button>
        <Button kind="primary" onClick={approve} disabled={busy}>{busy ? "Approving…" : a.type === "rollback" ? "Approve rollback" : a.type === "pull_request" ? "Approve and open PR" : "I set it: check and redeploy"}</Button>
      </div>
    </dialog>
  );
}

function Events({ events, traffic }: { events: any[]; traffic: Record<string, number> }) {
  if (!events.length) return null;
  return (
    <details id="events" className="rounded-md border border-border bg-panel" open={location.hash === "#events"}>
      <summary className="cursor-pointer px-4 py-2.5 text-[13px] font-semibold uppercase tracking-wide text-muted">
        Browser error events ({events.length} latest{traffic.generated ? `, ${traffic.generated} from generated traffic` : ""})
      </summary>
      <ul className="divide-y divide-border border-t border-border">
        {events.map((e) => (
          <li key={e.id} className="px-4 py-2 text-[13px]">
            <div className="flex flex-wrap items-center gap-2"><span className="font-mono text-faint">#{e.id}</span><Time iso={e.received_at} mode="clock" />
              {e.traffic === "generated" && <Tag tone="warn">generated traffic</Tag>}<span>{e.message}</span></div>
            <pre className="mt-1 overflow-x-auto font-mono text-[11.5px] text-muted">{e.stack}</pre>
          </li>
        ))}
      </ul>
    </details>
  );
}
