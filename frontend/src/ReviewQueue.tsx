import { useState } from "react";
import { Absence, api } from "./api";
import { noticeHours } from "./Absences";
import { Badge, Card, Code, CODE_LABEL, Icon, OpenRefs, PageHead, Person, SourcesLink, hhmm, shortDate } from "./ui";
import { Loadable, useLoad } from "./useLoad";

const CODES = ["SKP", "SKU", "LTN", "CLN", "BRV", "JRY", "FEM", "PER"];

function Item({ a, onDone, onOpen, onJourney }: { a: Absence; onDone: () => void; onOpen: OpenRefs; onJourney: (id: number) => void }) {
  const [code, setCode] = useState(a.code ?? "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const override = code !== a.code;
  const h = noticeHours(a);

  const decide = async (action: "approve" | "reject") => {
    setBusy(true);
    try {
      const r = await api.decide(a.id, action, action === "approve" ? code : null, note);
      setResult({ ok: true, text: r.result === "written" ? `Written to payroll as ${code}, submission ${r.submission_id}${r.final_status ? `, ${r.final_status.toLowerCase()}` : ""}.` : `${r.result}${r.reason ? `: ${r.reason}` : ""}` });
      onDone();
    } catch (e) {
      setResult({ ok: false, text: String(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <div className="stack" style={{ gap: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
          <Person name={a.employee_name ?? "Unidentified worker"} sub={`${a.building ?? "building unknown"} · ${shortDate(a.date)} · ${a.shift?.toLowerCase() ?? "?"} shift`} />
          <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
            <button className="link small" onClick={() => onJourney(a.id)}><Icon name="arrow" size={12} />journey</button>
            <SourcesLink title={`${a.source} ${a.source_ref}`} refs={[{ source: a.source, ref: a.source_ref }, ...(a.employee_id ? [{ source: "employee", ref: a.employee_id }] : [])]} onOpen={onOpen} />
          </div>
        </div>
        <blockquote style={{ margin: 0 }}>{a.message}</blockquote>
        <div className="small muted">Received {a.received_at ? `${shortDate(a.received_at)} ${hhmm(a.received_at)}` : "at an unknown time"} ({a.received_basis}){h !== null ? ` · ${h.toFixed(1)} h before the shift` : ""}</div>
        <div style={{ background: "var(--warn-soft)", borderRadius: 10, padding: "10px 12px", display: "flex", gap: 10 }}>
          <span className="warn"><Icon name="alert" size={16} /></span>
          <div><div className="strong small">Why a person must decide</div><div className="small">{a.reason}</div></div>
        </div>
        {a.actions?.map((x, i) => <div key={i} className="small muted">Earlier decision: {x.action} {x.code ?? ""} {x.note ? `(${x.note})` : ""}, {x.result}</div>)}
        {result ? (
          <div className={`small strong ${result.ok ? "good" : "crit"}`}><Icon name={result.ok ? "check" : "alert"} size={13} /> {result.text}</div>
        ) : (
          <div className="stack" style={{ gap: 8, borderTop: "1px solid var(--line)", paddingTop: 12 }}>
            <div className="small">The rules propose <Code code={a.code} /> <span className="muted">{a.code ? CODE_LABEL[a.code] : ""}: {a.rule ?? "no rule applied"}</span></div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <select value={code} onChange={(e) => setCode(e.target.value)} aria-label="Payroll code">
                {!a.code && <option value="">Select a payroll code</option>}
                {CODES.map((c) => <option key={c} value={c}>{c} · {CODE_LABEL[c]}</option>)}
              </select>
              <input aria-label="Decision note" placeholder={override ? "Why a different code (required)" : "Note for the audit log"} value={note} onChange={(e) => setNote(e.target.value)} style={{ flex: 1, minWidth: 220 }} />
              <button className="btn" disabled={busy || !code || !a.payroll_id || !a.date || (override && !note.trim())} onClick={() => decide("approve")}><Icon name="check" size={14} />Approve and write</button>
              <button className="btn ghost" disabled={busy} onClick={() => decide("reject")}>Reject</button>
            </div>
            {override && !note.trim() && <div className="xs warn">Choosing a code other than {a.code} needs a note saying why.</div>}
            {!a.payroll_id && <div className="xs muted">This worker has no active payroll record, so the absence can only be rejected for now.</div>}
          </div>
        )}
      </div>
    </Card>
  );
}

export function ReviewQueue({ onOpen, onJourney }: { onOpen: OpenRefs; onJourney: (id: number) => void }) {
  const state = useLoad(api.review);
  const [section, setSection] = useState<"absences" | "exceptions">("absences");
  return (
    <Loadable state={state} what="the review queue">
      {(d) => (
        <div className="stack">
          <PageHead eyebrow="Human in the loop" title="Review queue">
            Inspect the original message and proposed payroll code before recording a decision.
          </PageHead>
          <nav className="analysis-nav" aria-label="Review category">
            <button aria-pressed={section === "absences"} onClick={() => setSection("absences")}>Held absences <b>{d.absences.length}</b></button>
            <button aria-pressed={section === "exceptions"} onClick={() => setSection("exceptions")}>Data exceptions <b>{d.low_confidence_exceptions.length}</b></button>
          </nav>
          {section === "absences" && <>
          {d.absences.length === 0 && <Card><p className="empty"><Icon name="check" /> Nothing is waiting for review.</p></Card>}
          <div className={d.absences.length > 1 ? "grid-2" : "stack"} style={d.absences.length > 1 ? undefined : { maxWidth: 760 }}>
            {d.absences.map((a) => <Item key={a.id} a={a} onDone={state.reload} onOpen={onOpen} onJourney={onJourney} />)}
          </div>
          </>}
          {section === "exceptions" && <Card flush title="Low-confidence records" sub={`${d.low_confidence_exceptions.length} records the system resolved with doubt, or could not resolve`}>
            <div className="table-wrap">
              <table className="t">
                <thead><tr><th>Source</th><th>Record</th><th>Issue</th><th>Action taken</th><th className="r">Confidence</th></tr></thead>
                <tbody>{d.low_confidence_exceptions.map((e) => (
                  <tr key={e.id}>
                    <td className="small">{e.source}</td><td className="small mono"><button className="figure" onClick={() => onOpen(e.issue, [{ source: "exception", ref: `${e.source}|${e.record_ref}|${e.issue}`.slice(0, 400) }])}>{e.record_ref}</button></td><td className="small">{e.issue}</td>
                    <td className="small muted">{e.action_taken}</td>
                    <td className="r"><Badge tone={e.confidence < 0.3 ? "crit" : "warn"}>{(e.confidence * 100).toFixed(0)}%</Badge></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </Card>}
        </div>
      )}
    </Loadable>
  );
}
