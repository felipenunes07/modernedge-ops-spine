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
  const scale = 24;
  return (
    <div style={{ minWidth: 110 }} title={`${h.toFixed(1)} hours before the shift; 4 required`}>
      <div className={`small strong tnum ${late ? "crit" : ""}`}>{h < 0 ? "after start" : `${h.toFixed(1)} h`}</div>
      <div className="notice-bar" style={{ height: 6, margin: "3px 0 0" }}>
        <span className={`fill ${late ? "late" : ""}`} style={{ width: `${Math.max(2, Math.min(100, (Math.max(h, 0) / scale) * 100))}%` }} />
        <span className="req" style={{ left: `${(4 / scale) * 100}%`, top: -2, bottom: -2 }} />
      </div>
    </div>
  );
}

export type AbsenceFilter = { building?: string; date?: string };

export function Absences({ initial, onOpen, onJourney }: { initial: AbsenceFilter; onOpen: OpenRefs; onJourney: (id: number) => void }) {
  const state = useLoad(api.absences);
  const [code, setCode] = useState<string | null>(null);
  const [decision, setDecision] = useState<"all" | "written" | "held">("all");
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
    const shown = rows.filter((r) =>
      (!code || r.code === code) &&
      (decision === "all" || (decision === "written" ? r.decision === "written" : r.decision !== "written")) &&
      (!building || r.building === building) && (!date || r.date === date) &&
      (!q || `${r.employee_name} ${r.message} ${r.building}`.toLowerCase().includes(q.toLowerCase())));
    const written = rows.filter((r) => r.decision === "written").length;
    const paid = rows.filter((r) => r.decision === "written" && r.code && PAID.has(r.code)).length;
    return (
      <div className="stack">
        <PageHead eyebrow="Call-outs to payroll" title="Absences">
          {rows.length} absences from the reception log and the managers' chat. {written} written to payroll exactly once ({paid} paid),
          {" "}{rows.length - written} held for a person to decide. Open any row to follow it from the message to the money.
        </PageHead>

        <Card>
          <div className="stack" style={{ gap: 12 }}>
            <div className="chips">
              <button className={`chip ${!code ? "on" : ""}`} onClick={() => setCode(null)}>All codes <span className="count">{rows.length}</span></button>
              {[...counts.entries()].sort((a, b) => b[1] - a[1]).map(([c, k]) => (
                <button key={c} className={`chip ${code === c ? "on" : ""}`} onClick={() => setCode(code === c ? null : c)}>
                  <Code code={c} /> {CODE_LABEL[c] ?? c} <span className="count">{k}</span>
                </button>
              ))}
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <div className="seg" role="group" aria-label="Decision">
                {(["all", "written", "held"] as const).map((d) => <button key={d} className={decision === d ? "on" : ""} onClick={() => setDecision(d)}>{d === "all" ? "All" : d === "written" ? "Written" : "Held"}</button>)}
              </div>
              <select value={building} onChange={(e) => setBuilding(e.target.value)} aria-label="Building">
                <option value="">All buildings</option>
                {buildings.map((b) => <option key={b}>{b}</option>)}
              </select>
              {date && <button className="chip on" onClick={() => setDate("")}>{shortDate(date)} <Icon name="x" size={12} /></button>}
              <input placeholder="Search name or message" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1, minWidth: 180 }} />
              <span className="small muted">{shown.length} shown</span>
            </div>
          </div>
        </Card>

        <Card flush>
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Date</th><th>Employee</th><th>Reason</th><th>Notice given</th><th>Code</th><th>Payroll</th><th>Source</th></tr></thead>
              <tbody>
                {shown.map((a) => (
                  <tr key={a.id} className="clickable" onClick={() => onJourney(a.id)} title="Open the full journey of this absence">
                    <td className="nowrap"><div className="strong">{shortDate(a.date)}</div><div className="xs muted">{a.shift?.toLowerCase()} shift</div></td>
                    <td><Person name={a.employee_name} sub={a.building ?? "building unknown"} /></td>
                    <td className="small">{a.kind ? a.kind.replace("_", " ").toLowerCase() : "-"}</td>
                    <td><Notice a={a} /></td>
                    <td><Code code={a.code} /></td>
                    <td>
                      {a.decision === "written"
                        ? <Badge tone="good" icon="check">{a.final_status ? a.final_status.toLowerCase() : "written"}</Badge>
                        : <Badge tone="warn" icon="clock">held</Badge>}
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
