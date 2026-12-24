import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Background, Handle, Position, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Card, ErrorBox, Loading, PageHeader, Sha, Status, providerName } from "../components/ui";
import { useApi } from "../live";

function ServiceNode({ data }: { data: any }) {
  const role = data.role as "symptom" | "cause" | "both" | null;
  const border = role ? "border-bad border-2" : "border-strong";
  return (
    <div className={`w-56 rounded-md bg-panel px-3 py-2 text-[12.5px] text-text shadow-sm ${border}`}>
      <Handle type="target" position={Position.Left} className="!bg-strong" />
      {data.kind === "service" ? (
        <>
          <div className="flex items-center justify-between"><span className="text-[13.5px] font-semibold">{data.name}</span>
            <span className="text-xs text-muted">{providerName(data.provider)}</span></div>
          <div className="mt-1.5 grid grid-cols-[72px_1fr] gap-y-1">
            <span className="text-muted">Provider</span><span><Status value={data.health.provider_status} /></span>
            <span className="text-muted">Users see</span><span><Status value={data.health.app_health} /></span>
            <span className="text-muted">Serving</span><span><Sha sha={data.health.live_deployment?.commit_sha} /></span>
          </div>
          {role && <div className="mt-1.5 text-xs font-semibold text-bad">{role === "symptom" ? "Symptom appears here" : role === "cause" ? "Cause deployed here" : "Symptom and cause"}</div>}
        </>
      ) : (
        <>
          <div className="text-[13.5px] font-semibold">{data.name}</div>
          <div className="text-xs text-muted">{data.sub}</div>
        </>
      )}
      <Handle type="source" position={Position.Right} className="!bg-strong" />
    </div>
  );
}

const nodeTypes = { svc: ServiceNode };

export default function ServiceMap() {
  const [params] = useSearchParams();
  const inc = params.get("incident");
  const { data, error, loading, reload } = useApi<any>(`/api/service-map${inc ? `?incident_id=${inc}` : ""}`, ["*"]);
  const { nodes, edges } = useMemo(() => {
    if (!data) return { nodes: [], edges: [] };
    const path = data.path;
    const ordered = [...data.nodes].sort((a: any, b: any) => (a.kind === "frontend" ? -1 : b.kind === "frontend" ? 1 : 0));
    const nodes: Node[] = [{ id: "users", type: "svc", position: { x: 0, y: 90 }, data: { kind: "users", name: "Browsers", sub: "Real and generated traffic" } }];
    ordered.forEach((s: any, i: number) => {
      const role = path && path.symptom === s.id && path.cause === s.id ? "both" : path?.symptom === s.id ? "symptom" : path?.cause === s.id ? "cause" : null;
      nodes.push({ id: s.id, type: "svc", position: { x: 300 + i * 300, y: 60 }, data: { ...s, kind: "service", role } });
    });
    data.repos.forEach((r: string, i: number) => nodes.push({ id: `repo:${r}`, type: "svc", position: { x: 450 + i * 300, y: 290 },
      data: { kind: "repo", name: r, sub: "GitHub repository (source)" } }));
    const front = ordered.filter((s: any) => s.kind === "frontend");
    const onPath = (a: string, b: string) => !!path && ((a === "users" && b === path.symptom) || (a === path.symptom && b === path.cause));
    const edges: Edge[] = [];
    front.forEach((s: any) => edges.push({ id: `u-${s.id}`, source: "users", target: s.id, label: "HTTPS",
      animated: onPath("users", s.id), style: { stroke: onPath("users", s.id) ? "var(--c-bad)" : "var(--c-strong)", strokeWidth: onPath("users", s.id) ? 2.5 : 1.5 } }));
    data.edges.forEach((e: any) => edges.push({ id: `${e.from}-${e.to}`, source: e.from, target: e.to, label: `calls (${e.origin})`,
      animated: onPath(e.from, e.to), style: { stroke: onPath(e.from, e.to) ? "var(--c-bad)" : "var(--c-strong)", strokeWidth: onPath(e.from, e.to) ? 2.5 : 1.5 } }));
    data.nodes.forEach((s: any) => s.repo && edges.push({ id: `r-${s.id}`, source: `repo:${s.repo}`, target: s.id, label: `deploys ${s.root_dir ?? ""}/`,
      style: { stroke: "var(--c-border)", strokeDasharray: "4 4" } }));
    return { nodes, edges };
  }, [data]);
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} retry={reload} />;
  const path = data?.path;
  return (
    <div className="space-y-4">
      <PageHeader title="Service map" sub="Services, providers, the links between them, and health. The path from symptom to cause is highlighted in red." />
      {path ? (
        <div className="rounded border border-bad/40 bg-bad-bg px-3 py-2 text-[13.5px] text-bad">
          <Link to={`/incidents/${path.incident_id}`} className="font-medium text-bad underline">Incident #{path.incident_id}</Link>: symptom in <b>{path.symptom}</b>
          {path.cause ? <>, cause ({path.status}) in <b>{path.cause}</b> deployment <span className="font-mono">{path.cause_deployment}</span></> : ", cause not identified yet"}.
        </div>
      ) : <div className="text-[13px] text-muted">No active incident. Links appear from configuration and from the API calls browsers report.</div>}
      <Card>
        <div style={{ height: 460 }} aria-label="Service map diagram">
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.15 }}
            nodesDraggable={false} nodesConnectable={false} proOptions={{ hideAttribution: true }}
            colorMode={document.documentElement.dataset.theme === "dark" ? "dark" : "light"}>
            <Background gap={24} color="var(--c-border)" />
          </ReactFlow>
        </div>
      </Card>
      <Card title="Links">
        <ul className="divide-y divide-border text-[13.5px]">
          {data.edges.map((e: any) => <li key={`${e.from}-${e.to}`} className="px-4 py-2"><b>{e.from}</b> calls <b>{e.to}</b> <span className="text-muted">via {e.via ?? "config"} ({e.origin})</span></li>)}
          {data.edges.length === 0 && <li className="px-4 py-2 text-muted">No links yet.</li>}
        </ul>
      </Card>
    </div>
  );
}
