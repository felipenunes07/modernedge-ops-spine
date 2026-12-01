import { useEffect, useRef, useState } from "react";
import { api, ChatAnswer } from "./api";
import { Badge, Icon, OpenRefs, PageHead } from "./ui";

type Turn = { q: string; a?: ChatAnswer; error?: string };

const EXAMPLES: [string, string][] = [
  ["overview", "Which building has the highest call-out rate, and how many call-outs drove it?"],
  ["payroll", "Who covered Andre Hayes's shift on October 9, and was it billed?"],
  ["billing", "Which coverage shifts at cost-plus buildings were never invoiced?"],
  ["building", "Which buildings are below their contracted headcount, and by how much?"],
  ["doc", "How much is overdue in receivables, and which invoices are oldest?"],
  ["info", "What will the weather be at Halcyon Tower tomorrow?"],
];

export function Chat({ onOpen }: { onOpen: OpenRefs }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns]);

  const ask = async (question: string) => {
    if (!question.trim() || busy) return;
    setBusy(true);
    setQ("");
    setTurns((t) => [...t, { q: question }]);
    try {
      const a = await api.chat(question);
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, a } : x)));
    } catch (e) {
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error: String(e) } : x)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack" style={{ maxWidth: 980 }}>
      <PageHead eyebrow="Grounded answers" title="Ask the data">
        Answers come only from this run's records, through read-only queries, and cite the records they rest on.
        A citation that does not exist is dropped, and when the data cannot answer, the answer says so.
      </PageHead>
      {turns.length === 0 && (
        <div className="suggest-grid">
          {EXAMPLES.map(([icon, e]) => (
            <button key={e} className="suggest" onClick={() => ask(e)} disabled={busy}><span className="muted"><Icon name={icon} /></span>{e}</button>
          ))}
        </div>
      )}
      <div className="chat-log">
        {turns.map((t, i) => (
          <div key={i} className="stack" style={{ gap: 10 }}>
            <div className="bubble-q">{t.q}</div>
            <div className="bubble-a">
              {!t.a && !t.error && <div className="muted small"><span className="skeleton" style={{ display: "inline-block", width: 180, height: 12 }} /> Querying the records…</div>}
              {t.error && <div className="crit small">{t.error}</div>}
              {t.a && (
                <>
                  {!t.a.answerable && <Badge tone="warn" icon="info">The data cannot answer this</Badge>}
                  <div style={{ whiteSpace: "pre-wrap" }}>{t.a.answer}</div>
                  {t.a.citations.length > 0 && (
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                      <button className="btn ghost sm" onClick={() => onOpen(t.q, t.a!.citations)}><Icon name="link" size={12} />{t.a.citations.length} cited record{t.a.citations.length === 1 ? "" : "s"}</button>
                      <span className="xs muted mono">{t.a.citations.slice(0, 4).map((c) => `${c.source}/${c.ref}`).join("  ")}{t.a.citations.length > 4 ? " …" : ""}</span>
                    </div>
                  )}
                  {t.a.rejected_citations.length > 0 && <div className="xs warn">Dropped {t.a.rejected_citations.length} citation{t.a.rejected_citations.length > 1 ? "s" : ""} that do not exist in the data.</div>}
                  {t.a.queries.length > 0 && (
                    <details><summary className="xs muted" style={{ cursor: "pointer" }}>{t.a.queries.length} read-only quer{t.a.queries.length === 1 ? "y" : "ies"} run</summary>
                      <div className="stack" style={{ gap: 6, marginTop: 6 }}>{t.a.queries.map((x, j) => <pre key={j} className="json">{x}</pre>)}</div>
                    </details>
                  )}
                </>
              )}
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>
      <form className="ask-bar" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about headcount, call-outs, coverage, revenue, margin, receivables…" disabled={busy} aria-label="Question" />
        <button className="btn" disabled={busy || !q.trim()}><Icon name="spark" size={14} />Ask</button>
      </form>
    </div>
  );
}
