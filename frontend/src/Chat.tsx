import { useState } from "react";
import { api, ChatAnswer, Ref } from "./api";

type Turn = { q: string; a?: ChatAnswer; error?: string };

const EXAMPLES = [
  "Which building has the highest call-out rate, and how many call-outs drove it?",
  "Who covered Andre Hayes's shift on October 9, and was it billed?",
  "Which coverage shifts at cost-plus buildings were never invoiced?",
  "What will the weather be at Halcyon Tower tomorrow?",
];

export function Chat({ onOpen }: { onOpen: (title: string, refs: Ref[]) => void }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);

  const ask = async (question: string) => {
    if (!question.trim()) return;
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
    <div className="stack chat">
      <section className="card">
        <div className="card-head">
          <h2>Ask the data</h2>
          <span className="muted">Answers come only from this run's records, with the records cited. If the data cannot answer, it says so.</span>
        </div>
        <div className="examples">{EXAMPLES.map((e) => <button key={e} className="chip" onClick={() => ask(e)} disabled={busy}>{e}</button>)}</div>
      </section>
      {turns.map((t, i) => (
        <section key={i} className="card">
          <p className="question">{t.q}</p>
          {!t.a && !t.error && <p className="muted">Looking it up…</p>}
          {t.error && <p className="bad">{t.error}</p>}
          {t.a && (
            <>
              <p className={t.a.answerable ? "" : "warn-text"}>{t.a.answer}</p>
              {t.a.citations.length > 0 && (
                <div className="cites">
                  <button className="link" onClick={() => onOpen(t.q, t.a!.citations)}>Open the {t.a.citations.length} cited record{t.a.citations.length === 1 ? "" : "s"}</button>
                  <span className="muted small"> {t.a.citations.slice(0, 6).map((c) => `${c.source}/${c.ref}`).join(", ")}{t.a.citations.length > 6 ? "…" : ""}</span>
                </div>
              )}
              {t.a.rejected_citations.length > 0 && (
                <p className="warn-text small">Dropped {t.a.rejected_citations.length} citation(s) that do not exist in the data.</p>
              )}
              {t.a.queries.length > 0 && (
                <details><summary className="small muted">{t.a.queries.length} quer{t.a.queries.length === 1 ? "y" : "ies"} run</summary>
                  {t.a.queries.map((x, j) => <pre key={j} className="json">{x}</pre>)}
                </details>
              )}
            </>
          )}
        </section>
      ))}
      <form className="ask" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about headcount, call-outs, coverage, revenue, margin, receivables…" disabled={busy} />
        <button disabled={busy || !q.trim()}>Ask</button>
      </form>
    </div>
  );
}
