import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

type Tone = "ok" | "warn" | "bad" | "info" | "neutral";

const TONE: Record<Tone, string> = {
  ok: "text-ok bg-ok-bg",
  warn: "text-warn bg-warn-bg",
  bad: "text-bad bg-bad-bg",
  info: "text-info bg-info-bg",
  neutral: "text-neutral bg-neutral-bg",
};
const DOT: Record<Tone, string> = { ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", info: "bg-info", neutral: "bg-neutral" };

const STATUS: Record<string, [Tone, string]> = {
  // deployments
  live: ["ok", "Live"], superseded: ["neutral", "Superseded"], building: ["info", "Building"],
  queued: ["neutral", "Queued"], failed: ["bad", "Failed"], cancelled: ["neutral", "Cancelled"],
  // app health
  healthy: ["ok", "Healthy"], degraded: ["bad", "Errors"], down: ["bad", "Down"], unknown: ["neutral", "Unknown"],
  // incidents
  open: ["bad", "Open"], investigating: ["info", "Investigating"], identified: ["warn", "Cause identified"],
  mitigating: ["info", "Fix running"], resolved: ["ok", "Resolved"],
  // investigation result
  confirmed: ["info", "Confirmed"], hypothesis: ["warn", "Hypothesis"], inconclusive: ["neutral", "Inconclusive"],
  // actions
  proposed: ["neutral", "Awaiting approval"], approved: ["info", "Approved"], running: ["info", "Running"],
  succeeded: ["ok", "Succeeded"], rejected: ["neutral", "Rejected"],
  // impact
  outage: ["bad", "Outage"], blocked_release: ["warn", "Blocked release"],
};

export function Status({ value, label, title }: { value: string; label?: string; title?: string }) {
  const [tone, text] = STATUS[value] ?? ["neutral", value];
  return (
    <span title={title} className={`inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ${TONE[tone]}`}>
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${DOT[tone]}`} />
      {label ?? text}
    </span>
  );
}

export function Tag({ children, title, tone = "neutral" }: { children: ReactNode; title?: string; tone?: Tone }) {
  return (
    <span title={title} className={`inline-flex items-center rounded border border-border px-1.5 py-px text-xs whitespace-nowrap ${tone === "neutral" ? "text-muted" : TONE[tone]}`}>
      {children}
    </span>
  );
}

const PROVIDER_NAME: Record<string, string> = { vercel: "Vercel", render: "Render", github: "GitHub" };
export function Provider({ name }: { name: string }) {
  return <Tag>{PROVIDER_NAME[name] ?? name}</Tag>;
}
export const providerName = (p: string) => PROVIDER_NAME[p] ?? p;

export function Sha({ sha, len = 7 }: { sha?: string | null; len?: number }) {
  if (!sha) return <span className="text-faint">-</span>;
  return <code className="font-mono text-[12.5px]" title={sha}>{sha.slice(0, len)}</code>;
}

export function Mono({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <code className={`font-mono text-[12.5px] ${className}`}>{children}</code>;
}

function useNow(ms = 15000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(id); }, [ms]);
  return now;
}

export function parseTime(iso?: string | null): Date | null {
  if (!iso) return null;
  return new Date(iso.endsWith("Z") ? iso : iso + "Z");
}

export function ago(iso?: string | null, now = Date.now()): string {
  const d = parseTime(iso);
  if (!d) return "-";
  const s = Math.round((now - d.getTime()) / 1000);
  if (s < 5) return "just now";
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function clock(iso?: string | null): string {
  const d = parseTime(iso);
  return d ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "-";
}

export function Time({ iso, mode = "both" }: { iso?: string | null; mode?: "both" | "clock" | "ago" }) {
  const now = useNow();
  const d = parseTime(iso);
  if (!d) return <span className="text-faint">-</span>;
  const title = d.toLocaleString();
  return (
    <time dateTime={iso!} title={title} className="tabular whitespace-nowrap">
      {mode !== "ago" && clock(iso)}
      {mode === "both" && <span className="text-faint"> · </span>}
      {mode !== "clock" && <span className={mode === "both" ? "text-faint" : ""}>{ago(iso, now)}</span>}
    </time>
  );
}

export function Card({ title, actions, children, className = "", id }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; id?: string;
}) {
  return (
    <section id={id} className={`rounded-md border border-border bg-panel ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-2.5">
          <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div>{children}</div>
    </section>
  );
}

export function PageHeader({ title, sub, right }: { title: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {sub && <div className="mt-0.5 text-muted">{sub}</div>}
      </div>
      {right && <div className="flex items-center gap-2">{right}</div>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-4 py-6 text-center text-muted">{children}</div>;
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return <div className="px-4 py-6 text-muted" role="status">{what}…</div>;
}

export function ErrorBox({ error, retry }: { error: string; retry?: () => void }) {
  return (
    <div role="alert" className="m-3 rounded border border-bad/30 bg-bad-bg px-3 py-2 text-bad">
      {error}
      {retry && <button onClick={retry} className="ml-3 underline">Retry</button>}
    </div>
  );
}

export function Button({ children, onClick, kind = "default", disabled, type = "button", title, className = "" }: {
  children: ReactNode; onClick?: () => void; kind?: "default" | "primary" | "danger" | "ghost"; disabled?: boolean;
  type?: "button" | "submit"; title?: string; className?: string;
}) {
  const styles = {
    default: "border border-strong bg-panel hover:bg-panel2 text-text",
    primary: "border border-accent bg-accent text-panel hover:opacity-90",
    danger: "border border-bad bg-bad text-panel hover:opacity-90",
    ghost: "border border-transparent text-accent hover:bg-panel2",
  }[kind];
  return (
    <button type={type} onClick={onClick} disabled={disabled} title={title}
      className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-[13px] font-medium disabled:cursor-not-allowed disabled:opacity-50 ${styles} ${className}`}>
      {children}
    </button>
  );
}

export function DepLink({ id, children }: { id: string; children?: ReactNode }) {
  return <Link to={`/deployments/${encodeURIComponent(id)}`} className="font-mono text-[12.5px]">{children ?? id}</Link>;
}

export function KV({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5">
      {items.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function duration(s?: number | null) {
  if (s == null) return "-";
  return s < 60 ? `${s.toFixed(1)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}

/** Renders `code` spans from plain text (used for investigator summaries and notes). */
export function Rich({ text }: { text: string }) {
  const parts = text.split(/(`[^`]+`)/g);
  return <>{parts.map((p, i) => p.startsWith("`") && p.endsWith("`") && p.length > 2
    ? <code key={i} className="rounded bg-panel2 px-1 font-mono text-[0.92em]">{p.slice(1, -1)}</code> : <span key={i}>{p}</span>)}</>;
}
