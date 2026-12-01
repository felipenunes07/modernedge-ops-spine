import { useEffect, useState } from "react";
import { Absence, api, ExceptionRow, Ref, RunInfo } from "./api";
import { Billing } from "./Billing";
import { BuildingView } from "./BuildingView";
import { Chat } from "./Chat";
import { KpiPanel } from "./KpiPanel";
import { ReviewQueue } from "./ReviewQueue";
import { SourcePanel } from "./SourcePanel";

type Tab = "kpis" | "building" | "payroll" | "billing" | "review" | "chat" | "exceptions";

function Payroll({ onOpen }: { onOpen: (t: string, r: Ref[]) => void }) {
  const [rows, setRows] = useState<Absence[]>([]);
  useEffect(() => { api.absences().then(setRows); }, []);
  return (
    <section className="card">
      <div className="card-head"><h2>Call-outs to payroll ({rows.length})</h2><span className="muted">One row per absence decided; the status is what payroll reports</span></div>
      <div className="scroll-x">
        <table className="grid">
          <thead><tr><th>Date</th><th>Employee</th><th>Building</th><th>Reason</th><th>Code</th><th>Decision</th><th>Payroll</th><th>Rule or hold reason</th><th /></tr></thead>
          <tbody>{rows.map((a) => (
            <tr key={a.id}>
              <td className="num">{a.date}</td>
              <td>{a.employee_name ?? <span className="muted">unknown</span>}</td>
              <td className="small">{a.building}</td>
              <td className="small">{a.kind?.replace("_", " ").toLowerCase()}</td>
              <td><code>{a.code}</code></td>
              <td><span className={`status ${a.decision === "written" ? "s-present" : "s-absent"}`}>{a.decision.replaceAll("_", " ")}</span></td>
              <td className="small">{a.submission_id} {a.final_status}</td>
              <td className="small">{a.decision === "written" ? a.rule : a.reason}</td>
              <td><button className="link" onClick={() => onOpen(`${a.employee_name ?? "Absence"} ${a.date ?? ""}`, [{ source: a.source, ref: a.source_ref }, { source: `${a.source}_extraction`, ref: a.source_ref }])}>sources</button></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  );
}

function Exceptions({ onOpen }: { onOpen: (t: string, r: Ref[]) => void }) {
  const [rows, setRows] = useState<ExceptionRow[]>([]);
  const [filter, setFilter] = useState("");
  useEffect(() => { api.exceptions().then(setRows); }, []);
  const shown = rows.filter((r) => `${r.source} ${r.record_ref} ${r.issue}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <section className="card">
      <div className="card-head"><h2>Exceptions ({shown.length})</h2><input placeholder="Filter" value={filter} onChange={(e) => setFilter(e.target.value)} /></div>
      <table className="grid">
        <thead><tr><th>Source</th><th>Record</th><th>Issue</th><th>Action taken</th><th className="num">Conf.</th><th /></tr></thead>
        <tbody>{shown.map((e) => (
          <tr key={e.id}><td className="small">{e.source}</td><td className="small"><code>{e.record_ref}</code></td><td>{e.issue}</td><td className="muted">{e.action_taken}</td><td className="num">{e.confidence}</td>
            <td>{e.refs?.length ? <button className="link" onClick={() => onOpen(e.record_ref, e.refs ?? [])}>sources</button> : null}</td></tr>
        ))}</tbody>
      </table>
    </section>
  );
}

export default function App() {
  const [tab, setTab] = useState<Tab>("kpis");
  const [run, setRun] = useState<RunInfo | null>(null);
  const [panel, setPanel] = useState<{ title: string; refs: Ref[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const open = (title: string, refs: Ref[]) => setPanel({ title, refs });

  useEffect(() => { api.run().then(setRun, (e) => setError(String(e))); }, []);

  const tabs: [Tab, string][] = [
    ["kpis", "KPIs"], ["building", "Building view"], ["payroll", "Payroll"], ["billing", "Billing"],
    ["review", `Review queue${run ? ` (${run.summary.held})` : ""}`], ["chat", "Ask"], ["exceptions", "Exceptions"],
  ];

  return (
    <div className="app">
      <header className="top">
        <div>
          <div className="eyebrow">Operations and financial spine</div>
          <h1>{run ? `Period ${run.period}` : "Loading…"}</h1>
        </div>
        {run && (
          <div className="facts">
            <span><strong>{run.summary.written}</strong> absences written</span>
            <span><strong>{run.summary.held}</strong> held</span>
            <span><strong>{run.summary.exceptions}</strong> exceptions</span>
            <span className={run.summary.ties_ok ? "good" : "bad"}>{run.summary.ties_ok ? "Revenue and labor tie" : "Tie-out failed"}</span>
            {run.summary.payroll_mode === "dry-run" && <span className="pill warn">payroll dry-run</span>}
          </div>
        )}
      </header>
      <nav className="tabs">{tabs.map(([k, label]) => (
        <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>
      ))}</nav>
      <main>
        {error && <p className="bad">The API has no stored run yet: {error}</p>}
        {tab === "kpis" && <KpiPanel run={run} onOpen={open} />}
        {tab === "building" && <BuildingView onOpen={open} />}
        {tab === "payroll" && <Payroll onOpen={open} />}
        {tab === "billing" && <Billing onOpen={open} />}
        {tab === "review" && <ReviewQueue onOpen={open} />}
        {tab === "chat" && <Chat onOpen={open} />}
        {tab === "exceptions" && <Exceptions onOpen={open} />}
      </main>
      {panel && <SourcePanel title={panel.title} refs={panel.refs} onClose={() => setPanel(null)} />}
    </div>
  );
}
