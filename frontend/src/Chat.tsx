import { useEffect, useRef, useState } from "react";
import { api, ChatAnswer, RunInfo } from "./api";
import { useLoad } from "./useLoad";
import { Badge, Icon, OpenRefs, PageHead } from "./ui";

type Turn = { q: string; a?: ChatAnswer; error?: string };

const EXAMPLES = [
  ["clock", "Attendance", "Which building has the highest call-out rate, and how many shifts were affected?"],
  ["billing", "Coverage billing", "Which filled coverage shifts are still waiting for an invoice?"],
  ["building", "Staffing", "Which buildings are below their contracted headcount, and by how much?"],
  ["doc", "Receivables", "How much is overdue, and which open invoices are oldest?"],
];

export function Chat({ onOpen, run }: { onOpen: OpenRefs; run: RunInfo | null }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const portfolio = useLoad(api.kpis);
  const topUnbilled = [...(portfolio.data?.buildings ?? [])].sort((a,b) => Number(b.figures.unbilled_coverage_dollars) - Number(a.figures.unbilled_coverage_dollars))[0];
  const examples = EXAMPLES.map(([icon, label, question]) => [icon, label, icon === "billing" && topUnbilled?.figures.unbilled_coverage_count
    ? `Which shifts at ${topUnbilled.building} account for its unbilled coverage, and how much is each worth?` : question]);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { if (turns.length) end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns]);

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

  const composer = (
    <form className="ask-bar" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about the portfolio…" disabled={busy} aria-label="Question" />
        <button className="btn" disabled={busy || !q.trim()}>Ask <Icon name="arrow" size={14} /></button>
      </form>
  );

  return (
    <div className="task-page chat-workspace evidence-workspace">
      <PageHead title="Ask the data" />
      <div className="chat-scope"><span>Service period <b>{run?.period ?? "Unavailable"}</b></span>{portfolio.data && <span>{portfolio.data.buildings.length} buildings</span>}</div>
      {turns.length === 0 && composer}
      {turns.length === 0 && (
        <section className="investigations"><h2>Questions to investigate</h2><div className="investigation-list">
          {examples.map(([icon, label, e]) => (
            <button key={e} className="suggest" onClick={() => ask(e)} disabled={busy}><span className="suggest-title"><Icon name={icon}/>{label}</span><span>{e}</span><Icon name="arrow" size={14}/></button>
          ))}
        </div></section>
      )}
      <div className="chat-log" aria-live="polite">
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
                      <div className="citation-list">{t.a.citations.slice(0, 4).map(c => <button key={JSON.stringify([c.source,c.ref])} className="citation" onClick={() => onOpen(t.q, [c])}><Icon name="doc" size={12}/><span>{c.source}</span><b translate="no">{c.ref}</b></button>)}</div>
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
      {turns.length > 0 && composer}
    </div>
  );
}
