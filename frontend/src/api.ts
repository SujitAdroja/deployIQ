export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function handle(res: Response) {
  const text = await res.text();
  let body: any = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = text; }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    if (body && typeof body === "object") {
      const d = body.detail ?? body.error;
      if (typeof d === "string") msg = d;
      else if (d && typeof d === "object") msg = d.error || d.message || JSON.stringify(d);
    } else if (typeof body === "string" && body) msg = body.slice(0, 200);
    throw new ApiError(res.status, msg);
  }
  return body;
}

export async function getJSON<T = any>(path: string): Promise<T> {
  let res: Response;
  try { res = await fetch(path); } catch { throw new ApiError(0, "Cannot reach the DeployIQ backend"); }
  return handle(res);
}

export async function postJSON<T = any>(path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                              body: body === undefined ? undefined : JSON.stringify(body) });
  } catch { throw new ApiError(0, "Cannot reach the DeployIQ backend"); }
  return handle(res);
}

export type DepStatus = "queued" | "building" | "live" | "failed" | "cancelled" | "superseded";

export interface Deployment {
  id: string; service_id: string; provider: string; environment: string; commit_sha: string | null;
  commit_message: string | null; author: string | null; status: DepStatus; provider_status: string;
  trigger: string | null; created_at: string | null; started_at: string | null; finished_at: string | null;
  duration_s: number | null;
}

export interface Health {
  provider_status: string; provider_status_raw: string | null; live_deployment: Deployment | null;
  latest_deployment: Deployment | null; app_health: "healthy" | "degraded" | "down"; recent_errors: number;
  open_incidents: number[]; suspected_cause_of: number[];
}

export interface Service {
  id: string; name: string; provider: string; provider_service_id: string; kind: string; url: string | null;
  repo: string | null; root_dir: string | null; auto_deploy: boolean | null; health: Health;
}

export interface Incident {
  id: number; title: string; kind: string; status: string; impact: string; service_id: string | null;
  deployment_id: string | null; error_count: number; opened_at: string; first_seen_at: string | null;
  last_seen_at: string | null; resolved_at: string | null; resolution: string | null; fingerprint: string;
}

export interface Action {
  id: number; incident_id: number; type: "rollback" | "pull_request" | "set_env_var"; status: string; title: string;
  target: Record<string, any>; target_hash: string; why: string; risk: string; side_effects: string[];
  params: Record<string, any>; result: Record<string, any> | null; error: string | null;
  created_at: string; approved_at: string | null; finished_at: string | null;
}

export interface EvidenceItem {
  id: number; type: string; ref: string; quote: string; why: string; verified: boolean; supports_cause: boolean;
}

export interface Step {
  seq: number; kind: string; tool: string | null; args: any; summary: string; output: any; duration_ms: number | null; at: string;
}

export interface InvestigationResult {
  summary: string; status: "confirmed" | "hypothesis" | "inconclusive"; confidence: string;
  cause_service: string | null; cause_deployment: string | null; cause_commit: string | null;
  affected_services: string[]; ruled_out: { deployment: string; why: string }[];
  actions: { type: string; why: string; risk: string }[]; verify: string[];
}

export interface Investigation {
  id: number; status: string; engine: string | null; fallback_reason: string | null;
  result: InvestigationResult | null; verification: any; error: string | null; usage: any;
  created_at: string; started_at: string | null; finished_at: string | null; steps: Step[]; evidence: EvidenceItem[];
}
