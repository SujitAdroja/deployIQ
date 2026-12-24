import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { getJSON } from "./api";

type Listener = (ev: { type: string; data: any }) => void;
interface LiveState { connected: boolean; subscribe: (fn: Listener) => () => void }

const LiveCtx = createContext<LiveState>({ connected: false, subscribe: () => () => {} });

export function LiveProvider({ children }: { children: ReactNode }) {
  const [connected, setConnected] = useState(false);
  const listeners = useRef(new Set<Listener>());
  useEffect(() => {
    const es = new EventSource("/api/events");
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (m) => {
      try {
        const ev = JSON.parse(m.data);
        listeners.current.forEach((fn) => fn(ev));
      } catch { /* ignore malformed */ }
    };
    es.addEventListener("hello", () => setConnected(true));
    return () => es.close();
  }, []);
  const subscribe = useCallback((fn: Listener) => {
    listeners.current.add(fn);
    return () => { listeners.current.delete(fn); };
  }, []);
  return <LiveCtx.Provider value={{ connected, subscribe }}>{children}</LiveCtx.Provider>;
}

export function useLive() {
  return useContext(LiveCtx);
}

/** Fetch JSON and refetch when a server event of one of `types` arrives ("*" = any). */
export function useApi<T = any>(path: string | null, types: string[] = ["*"]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const { subscribe, connected } = useLive();
  const timer = useRef<number | undefined>(undefined);
  const key = types.join(",");

  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await getJSON<T>(path);
      setData(d);
      setError(null);
    } catch (e: any) {
      setError(e.message || String(e));
    } finally {
      setLoading(false);
    }
  }, [path]);

  useEffect(() => { setLoading(true); setData(null); load(); }, [load]);

  useEffect(() => subscribe((ev) => {
    if (key === "*" || ev.type === "reset" || key.split(",").includes(ev.type)) {
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(load, 200);
    }
  }), [subscribe, load, key]);

  useEffect(() => {
    if (connected) return;
    const id = window.setInterval(load, 5000);   // fallback polling while the event stream is down
    return () => window.clearInterval(id);
  }, [connected, load]);

  return { data, error, loading, reload: load };
}
