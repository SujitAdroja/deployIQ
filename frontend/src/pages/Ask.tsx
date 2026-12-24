import { useState } from "react";
import { Link } from "react-router-dom";
import { postJSON } from "../api";
import { Button, Card, ErrorBox, Mono, PageHeader, Tag } from "../components/ui";
import { useApi } from "../live";

export default function Ask() {
  const { data: qs } = useApi<any>("/api/ask/questions", []);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const ask = async (question: string) => {
    setQ(question); setBusy(true); setErr(null); setAnswer(null);
    try { setAnswer(await postJSON("/api/ask", { question })); } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Ask" sub="Questions answered with the same read-only tools the investigator uses, with links to sources." />
      {qs && !qs.llm && (
        <div className="rounded border border-border bg-panel2 px-3 py-2 text-[13px] text-muted" role="note">
          No LLM key is set, so only the fixed questions below are supported. Add <Mono>LLM_API_KEY</Mono> to <Mono>.env</Mono> for free-form questions.
        </div>
      )}
      <form onSubmit={(e) => { e.preventDefault(); if (q.trim().length >= 3) ask(q.trim()); }} className="flex gap-2">
        <label htmlFor="askq" className="sr-only">Question</label>
        <input id="askq" value={q} onChange={(e) => setQ(e.target.value)} placeholder="What changed before checkout broke?"
               className="flex-1 rounded border border-strong bg-panel px-3 py-2" />
        <Button type="submit" kind="primary" disabled={busy}>{busy ? "Asking…" : "Ask"}</Button>
      </form>
      <div className="flex flex-wrap gap-2">
        {qs?.fixed.map((f: any) => <Button key={f.id} onClick={() => ask(f.text)} disabled={busy}>{f.text}</Button>)}
      </div>
      {err && <ErrorBox error={err} />}
      {answer && (
        <Card title="Answer" actions={<Tag>engine: {answer.engine}</Tag>}>
          <div className="space-y-3 px-4 py-3">
            {answer.answer ? <div className="whitespace-pre-wrap text-[14px] leading-relaxed">{answer.answer}</div> : <div className="text-muted">{answer.note}</div>}
            {answer.sources?.length > 0 && (
              <div className="text-[13px]"><span className="text-muted">Sources: </span>
                {answer.sources.map((s: any, i: number) => <Link key={i} to={s.href} className="mr-3">{s.label}</Link>)}</div>
            )}
            {answer.answer && <div className="text-xs text-faint">{answer.note}</div>}
            {answer.steps?.length > 0 && (
              <details className="text-[13px]"><summary className="cursor-pointer text-muted">{answer.steps.length} tool call(s)</summary>
                <ol className="mt-1 space-y-0.5">{answer.steps.map((s: any) => <li key={s.seq}><Mono className="text-accent">{s.tool ?? "note"}</Mono> <span className="text-muted">{s.summary}</span></li>)}</ol>
              </details>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
