import { useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { useApi, useLive } from "./live";
import Overview from "./pages/Overview";
import Timeline from "./pages/Timeline";
import DeploymentPage from "./pages/Deployment";
import IncidentPage from "./pages/Incident";
import Incidents from "./pages/Incidents";
import ServiceMap from "./pages/ServiceMap";
import Ask from "./pages/Ask";
import Connections from "./pages/Connections";
import Demo from "./pages/Demo";

const NAV = [
  ["/", "Overview"],
  ["/timeline", "Timeline"],
  ["/incidents", "Incidents"],
  ["/map", "Service map"],
  ["/ask", "Ask"],
  ["/connections", "Connections"],
  ["/demo", "Demo controls"],
];

function ThemeToggle() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || "light");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("deployiq-theme", theme); } catch { /* private mode */ }
  }, [theme]);
  return (
    <button onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
      className="rounded px-2 py-1 text-[13px] text-muted hover:bg-panel2" aria-label="Switch colour theme">
      {theme === "dark" ? "Light theme" : "Dark theme"}
    </button>
  );
}

function ActiveIncidentCount() {
  const { data } = useApi<any[]>("/api/incidents?status=active", ["incident", "action"]);
  const n = data?.length ?? 0;
  if (!n) return null;
  return <span className="ml-auto rounded bg-bad-bg px-1.5 text-xs font-medium text-bad" aria-label={`${n} active`}>{n} active</span>;
}

export default function App() {
  const { connected } = useLive();
  const { data: conn } = useApi<any>("/api/connections", ["deployment", "reset"]);
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:bg-panel focus:p-2">Skip to content</a>
      <nav aria-label="Main" className="sticky top-0 flex h-screen w-48 shrink-0 flex-col border-r border-border bg-panel">
        <div className="px-4 pb-3 pt-4">
          <div className="text-[15px] font-semibold tracking-tight">DeployIQ</div>
          <div className="text-xs text-faint">Cross-provider incidents</div>
        </div>
        <ul className="flex flex-col gap-px px-2">
          {NAV.map(([to, label]) => (
            <li key={to}>
              <NavLink to={to} end={to === "/"}
                className={({ isActive }) => `flex items-center rounded px-2.5 py-1.5 text-[13.5px] hover:no-underline ${isActive ? "bg-accent-soft font-medium text-text" : "text-muted hover:bg-panel2 hover:text-text"}`}>
                {label}
                {to === "/incidents" && <ActiveIncidentCount />}
              </NavLink>
            </li>
          ))}
        </ul>
        <div className="mt-auto space-y-2 border-t border-border px-4 py-3 text-xs">
          {conn?.simulated && (
            <div className="rounded border border-warn/40 bg-warn-bg px-2 py-1 font-medium text-warn" role="note"
                 title="One or more providers run against the local simulator, not real accounts">
              Simulated providers
            </div>
          )}
          <div className="flex items-center gap-1.5 text-muted" aria-live="polite">
            <span aria-hidden className={`h-2 w-2 rounded-full ${connected ? "bg-ok" : "bg-bad"}`} />
            {connected ? "Live updates on" : "Disconnected, retrying"}
          </div>
          <div className="text-muted">Engine: {conn ? (conn.llm.configured ? `LLM (${conn.llm.model})` : "rules (no LLM key)") : "-"}</div>
          <ThemeToggle />
        </div>
      </nav>
      <main id="main" className="min-w-0 flex-1 px-6 py-5">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/timeline" element={<Timeline />} />
          <Route path="/deployments/:id" element={<DeploymentPage />} />
          <Route path="/incidents" element={<Incidents />} />
          <Route path="/incidents/:id" element={<IncidentPage />} />
          <Route path="/map" element={<ServiceMap />} />
          <Route path="/ask" element={<Ask />} />
          <Route path="/connections" element={<Connections />} />
          <Route path="/demo" element={<Demo />} />
          <Route path="*" element={<div className="text-muted">Page not found.</div>} />
        </Routes>
      </main>
    </div>
  );
}
