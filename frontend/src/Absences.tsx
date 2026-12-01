import { useState } from "react";
import { Absence, api } from "./api";
import { Badge, Card, Code, CODE_LABEL, Icon, OpenRefs, PageHead, PAID, Person, SourcesLink, shortDate } from "./ui";
import { Loadable, useLoad } from "./useLoad";

const START: Record<string, number> = { DAY: 7, NIGHT: 16 };

export function noticeHours(a: Absence): number | null {
  if (!a.received_at || !a.date || !a.shift || START[a.shift] === undefined) return null;
  const start = new Date(`${a.date}T${String(START[a.shift]).padStart(2, "0")}:00:00`);
  return (start.getTime() - new Date(a.received_at).getTime()) / 3600000;
}

function Notice({ a }: { a: Absence }) {
  const h = noticeHours(a);
  if (h === null) return <span className="faint">-</span>;
  const late = h < 4;
  return <span className={late ? "deficit" : "tnum"} title={`${h.toFixed(1)} hours before the shift`}>{h < 0 ? "After shift start" : `${h.toFixed(1)} h`}{late && h >= 0 && <small className="cell-detail">Under 4 h</small>}</span>;
}

export type AbsenceFilter = { building?: string; date?: string };

export function Absences({ initial, onOpen, onJourney }: { initial: AbsenceFilter; onOpen: OpenRefs; onJourney: (id: number) => void }) {
  const state = useLoad(api.absences);
  const [code, setCode] = useState<string | null>(null);
  const [decision, setDecision] = useState<"all" | "written" | "held" | "rejected" | null>(null);
  const [building, setBuilding] = useState<string>(initial.building ?? "");
  const [date, setDate] = useState<string>(initial.date ?? "");
  const [q, setQ] = useState("");

  return (
    <Loadable state={state} what="payroll decisions">
      {(rows) => body(rows)}
    </Loadable>
  );

  function body(rows: Absence[]) {
    const buildings = [...new Set(rows.map((r) => r.building).filter(Boolean) as string[])].sort();
    const counts = new Map<string, number>();
    rows.forEach((r) => r.code && counts.set(r.code, (counts.get(r.code) ?? 0) + 1));
    const isHeld = (r: Absence) => r.decision === "held_for_review" || r.decision === "deciding";
    const held = rows.filter(isHeld).length;
    const written = rows.filter(r => r.decision === "written").length;
    const rejected = rows.filter(r => r.decision === "rejected").length;
    const paid = rows.filter(r => r.decision === "written" && r.code && PAID.has(r.code)).length;
    const selected = decision ?? (held && !initial.building && !initial.date ? "held" : "all");
    const shown = rows.filter(r =>
      (!code || r.code === code) &&
      (selected === "all" || (selected === "held" ? isHeld(r) : r.decision === selected)) &&
      (!building || r.building === building) && (!date || r.date === date) &&
      (!q.trim() || `${r.employee_name ?? ""} ${r.message} ${r.building ?? ""}`.toLowerCase().includes(q.trim().toLowerCase())));
    return (
      <div className="task-page absences-page">
        <PageHead title="Absences and payroll" />
        <div className="report-spread"><section className="report-lead">
          <h2>Awaiting a payroll decision</h2>
          <button className="lead-value" onClick={() => {setDecision("held");setBuilding("");setDate("");setQ("");setCode(null);}}>{held} <small>{held === 1 ? "absence" : "absences"}</small></button>
          <a className="report-link" href="#/review">Open review queue <Icon name="arrow" size={14}/></a>
        </section><section className="pay-summary"><h2>Payroll outcomes</h2>
          <div><span>Written to payroll</span><b>{written} / {rows.length}</b></div>
          <div><span>Paid absence codes</span><b>{paid}</b></div>
          <div><span>Unpaid absence codes</span><b>{rows.filter(r => r.decision === "written" && r.code && !PAID.has(r.code)).length}</b></div>
        </section></div>
        <Card flush className="task-register" title="Absence register" sub={`${shown.length} matching records`}>
          <nav className="register-tabs" aria-label="Payroll decision">
            {([["held","Awaiting review",held],["written","Written",written],["rejected","Rejected",rejected],["all","All absences",rows.length]] as const)
              .filter(([key,,count]) => key !== "rejected" || count > 0).map(([key,label,count]) => <button key={key} aria-pressed={selected === key} onClick={() => setDecision(key)}>{label} <b>{count}</b></button>)}
          </nav>
          <div className="register-filters">
            <input aria-label="Search absences" placeholder="Search employee or message" value={q} onChange={e => setQ(e.target.value)}/>
            <select aria-label="Building" value={building} onChange={e => setBuilding(e.target.value)}><option value="">All buildings</option>{buildings.map(b => <option key={b} value={b} translate="no">{b}</option>)}</select>
            <select aria-label="Payroll code filter" value={code ?? ""} onChange={e => setCode(e.target.value || null)}><option value="">All codes</option>{[...counts.keys()].sort().map(c => <option value={c} key={c}>{c} · {CODE_LABEL[c] ?? c}</option>)}</select>
            {date && <button className="chip on" onClick={() => setDate("")}>{shortDate(date)} <Icon name="x" size={12}/></button>}
          </div>
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Date</th><th>Employee</th><th>Reason</th><th>Notice given</th><th>Code</th><th>Payroll</th><th>Source</th></tr></thead>
              <tbody>
                {shown.map((a) => (
                  <tr key={a.id} className="clickable" onClick={() => onJourney(a.id)} title="Open the full journey of this absence">
                    <td className="nowrap"><div className="strong">{shortDate(a.date)}</div><div className="xs muted">{a.shift?.toLowerCase()} shift</div></td>
                    <td><button className="person-link" onClick={e => {e.stopPropagation();onJourney(a.id);}}><Person name={a.employee_name} sub={a.building ?? "Building unknown"} /></button></td>
                    <td className="small">{a.kind ? a.kind.replace("_", " ").toLowerCase() : "-"}</td>
                    <td><Notice a={a} /></td>
                    <td><Code code={a.code} /></td>
                    <td>
                      {a.decision === "written"
                        ? <Badge tone="good" icon="check">{a.final_status ? a.final_status.toLowerCase() : "written"}</Badge>
                        : <Badge tone={isHeld(a) ? "warn" : "neutral"}>{isHeld(a) ? "Awaiting review" : a.decision}</Badge>}
                      {a.decision !== "written" && <div className="xs muted" style={{ maxWidth: 240, marginTop: 3 }}>{a.reason}</div>}
                    </td>
                    <td className="nowrap">
                      <div className="xs muted">{a.source === "reception_log" ? `Log row ${a.source_ref}` : "Managers' chat"}</div>
                      <SourcesLink title={`${a.employee_name ?? "Absence"} ${a.date ?? ""}`} refs={[{ source: a.source, ref: a.source_ref }, { source: `${a.source}_extraction`, ref: a.source_ref }]} onOpen={onOpen} />
                    </td>
                  </tr>
                ))}
                {shown.length === 0 && <tr><td colSpan={7} className="empty">No absence matches these filters.</td></tr>}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    );
  }
}
