import { useEffect, useState } from "react";
import { Absence, api, ExceptionRow, Ref } from "./api";

const CODES = ["SKP", "SKU", "LTN", "CLN", "BRV", "JRY", "FEM", "PER"];

function Item({ a, onDone, onOpen, onJourney }: { a: Absence; onDone: () => void; onOpen: (t: string, r: Ref[]) => void; onJourney: (id: number) => void }) {
  const [code, setCode] = useState(a.code ?? "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);

  const decide = async (action: "approve" | "reject") => {
    setBusy(true);
    try {
      const r = await api.decide(a.id, action, action === "approve" ? code : null, note);
      setResult(r.result === "written" ? `Written to payroll as ${code}: ${r.submission_id} (${r.final_status || "received"})` : `${r.result}${r.reason ? `: ${r.reason}` : ""}`);
      onDone();
    } catch (e) {
      setResult(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="card review">
      <div className="card-head">
        <div>
          <h3>{a.employee_name ?? "Unidentified worker"} · {a.date ?? "date unknown"} {a.shift ? `· ${a.shift.toLowerCase()}` : ""}</h3>
          <div className="muted small">{a.building ?? "building unknown"} · {a.source.replace("_", " ")} {a.source_ref} · received {a.received_at?.replace("T", " ").slice(0, 16)} ({a.received_basis})</div>
        </div>
        <button className="link" onClick={() => onJourney(a.id)}>journey</button>
        <button className="link" onClick={() => onOpen(`${a.source} ${a.source_ref}`, [{ source: a.source, ref: a.source_ref }, ...(a.employee_id ? [{ source: "employee", ref: a.employee_id }] : [])])}>sources</button>
      </div>
      <blockquote>{a.message}</blockquote>
      {a.summary && <p className="muted small">Read as: {a.summary}</p>}
      <p><strong>Why it is held.</strong> {a.reason}</p>
      {a.notes?.length > 0 && <ul className="small muted">{a.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
      {a.actions?.map((x, i) => <p key={i} className="small">Earlier decision: {x.action} {x.code ?? ""} {x.note ? `(${x.note})` : ""}, {x.result}</p>)}
      {result ? <p className="good">{result}</p> : (
        <div className="controls">
          <label>Code <select value={code} onChange={(e) => setCode(e.target.value)}>{CODES.map((c) => <option key={c}>{c}</option>)}</select></label>
          <input placeholder="Note for the audit log" value={note} onChange={(e) => setNote(e.target.value)} />
          <button disabled={busy || !a.payroll_id || !a.date || (code !== a.code && !note.trim())} onClick={() => decide("approve")}>Approve and write</button>
          {code !== a.code && !note.trim() && <span className="warn-text small">A code other than the proposed {a.code} needs a note.</span>}
          <button className="ghost" disabled={busy} onClick={() => decide("reject")}>Reject</button>
          {!a.payroll_id && <span className="muted small">No payroll record for this worker; it can only be rejected.</span>}
        </div>
      )}
      <p className="muted small">Proposed by the rules: <code>{a.code ?? "none"}</code> ({a.rule ?? "no rule applied"}).</p>
    </article>
  );
}

export function ReviewQueue({ onOpen, onJourney }: { onOpen: (title: string, refs: Ref[]) => void; onJourney: (id: number) => void }) {
  const [items, setItems] = useState<Absence[]>([]);
  const [low, setLow] = useState<ExceptionRow[]>([]);
  const load = () => api.review().then((d) => { setItems(d.absences); setLow(d.low_confidence_exceptions); });
  useEffect(() => { load(); }, []);

  return (
    <div className="stack">
      <section className="card">
        <div className="card-head">
          <h2>Absences held for review ({items.length})</h2>
          <span className="muted">Nothing here was written to payroll. Approving writes it once, with the code you choose, and logs who decided.</span>
        </div>
      </section>
      {items.map((a) => <Item key={a.id} a={a} onDone={load} onOpen={onOpen} onJourney={onJourney} />)}
      {items.length === 0 && <p className="muted">Nothing is waiting for review.</p>}
      <section className="card">
        <div className="card-head"><h2>Low-confidence records ({low.length})</h2><span className="muted">Resolved automatically with doubt, or not resolved</span></div>
        <table className="grid">
          <thead><tr><th>Source</th><th>Record</th><th>Issue</th><th>Action taken</th><th className="num">Conf.</th></tr></thead>
          <tbody>{low.map((e) => (
            <tr key={e.id}><td className="small">{e.source}</td><td className="small"><code>{e.record_ref}</code></td><td>{e.issue}</td><td className="muted">{e.action_taken}</td><td className="num">{e.confidence}</td></tr>
          ))}</tbody>
        </table>
      </section>
    </div>
  );
}
