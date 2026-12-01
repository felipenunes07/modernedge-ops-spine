import { useCallback, useEffect, useState } from "react";
import { useScreenScope } from "./useScreenScope";
import { Card, money, PageHead } from "./ui";
import { readJson } from "./MonthEnd";
import "./month-end.css";

type ChangedRecord = {source?:string; record_ref?:string; employee_id?:string; date?:string; shift?:string; issue?:string; occurrences:number};
type RecordChanges = {added:number; removed:number; added_records:ChangedRecord[]; removed_records:ChangedRecord[]};
type Run = {id:string;trigger:string; status:string; period:string|null;payroll_mode:string|null;
  started_at:string|null;finished_at:string|null;stage:string|null;
  stages:{name:string;started_at:string;finished_at:string|null}[];
  inputs:{name:string;format:string;accepted:number|null;rejected:number|null;issues:string[];headers?:string[];
    delimiter?:string;balance_as_of?:string|string[];date_order?:string;unit?:string}[];
  counters:Record<string,number>;payroll:Record<string,number>;summary:Record<string,number|string|boolean>;
  diff:{metric:string;before:number;after:number;delta:number}[];exception_changes?:{added:number;cleared:number};
  record_changes?:{absences:RecordChanges;exceptions:RecordChanges};
  error:string|null;audit_url:string|null;snapshot_id:number|null};
type Runs = {runs:Run[];active_id:string|null;payroll_mode:string};
const words = (s:string) => s.replaceAll("_"," ");
const value = (key:string,n:number) => key.endsWith("_cents") ? money(n/100) : n.toLocaleString("en-US");
const stamp = (s:string|null) => s ? new Date(s).toLocaleString("en-US",{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}) : "—";

export function Execution({onFinish,initialTab}:{onFinish:()=>void;initialTab:string}) {
  const [data,setData]=useState<Runs|null>(null), [selected,setSelected]=useState<string|null>(null);
  const [error,setError]=useState(""), [starting,setStarting]=useState(false);
  const [tab,setTab]=useState(initialTab);
  const [generation,reload]=useState(0);
  const refresh=useCallback(()=>reload(n=>n+1),[]);
  useEffect(()=>{
    let live=true, timer:ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next=await readJson<Runs>("/api/runs");
        if(!live) return;
        setData(next); setError("");
        if(next.active_id) timer=setTimeout(poll,1250);
        else if(data?.active_id) onFinish();
      } catch(e) {
        if (!live) return;
        setError(String(e));
        if (data?.active_id) timer=setTimeout(poll,3000);
      }
    }
    void poll(); return ()=>{live=false;clearTimeout(timer);};
  },[generation,data?.active_id,onFinish]);
  async function start() {
    setStarting(true); setError("");
    try{
      const result=await readJson<{id:string}>("/api/runs",{method:"POST",headers:{"content-type":"application/json"},body:"{}"});
      setSelected(result.id); setTab("Stages"); refresh();
    }catch(e){setError(String(e));}finally{setStarting(false);}
  }
  const run=data?.runs.find(r=>r.id===selected) ?? data?.runs[0];
  useScreenScope("runs", { tab, run_id: run?.id, snapshot_id: run?.snapshot_id, period: run?.period, status: run?.status,
    stage: run?.stage, payroll_mode: run?.payroll_mode, trigger: run?.trigger, input_count: run?.inputs.length });
  return <div className="task-page month-end"><PageHead title="Run history" actions={<button className="btn" disabled={!data || starting || !!data.active_id}
    onClick={()=>void start()}>{starting?"Starting…":data?.active_id?"Run in progress":"Run the month"}</button>}>
    {data && (data.payroll_mode==="live"?"Live payroll · eligible absences are submitted and verified.":"Simulation · payroll writes are disabled.")}
  </PageHead>{error && <p className="load-error" role="alert">{error} <button className="link" onClick={refresh}>Retry</button></p>}
  {!data && !error && <p>Loading executions…</p>}
  {data && !run && <p className="empty">No executions recorded yet.</p>}
  {run && <><div className="run-heading"><div><small>{run.period || "Reporting period pending"} · {run.trigger}</small>
    <h2>{run.status==="running"?words(run.stage || "Starting"):run.status==="succeeded"?"Completed run":words(run.status)}</h2>
    <p>{stamp(run.started_at)} — {stamp(run.finished_at)}</p></div>
    <div><label>Execution<select aria-label="Execution" value={run.id} onChange={e=>setSelected(e.target.value)}>
      {data?.runs.map(r=><option key={r.id} value={r.id}>{r.id} · {r.period || "Current period"} · {stamp(r.finished_at||r.started_at)} · {r.status}</option>)}</select></label>
      {run.audit_url && <a className="btn ghost" href={run.audit_url} download>Download audit ZIP</a>}</div></div>
    {run.error && <p role="alert">{run.error}</p>}
    <nav className="analysis-nav" aria-label="Execution evidence">{["Inputs","Stages","API and model","Payroll audit","Changes"].map(t=>
      <button key={t} aria-pressed={tab===t} onClick={()=>setTab(t)}>{t}</button>)}</nav>
    {tab==="Inputs" && <Card title="Files read"><div className="table-wrap"><table className="t"><thead><tr><th>File / record issues</th><th>Detected format</th>
      <th className="r">Accepted</th><th className="r">Rejected</th></tr></thead><tbody>{run.inputs.map((f,i)=><tr key={f.name+i}>
      <td><strong>{f.name}</strong>{f.issues?.length>0 && <details><summary>{f.issues.length} observations</summary><ul>{f.issues.map((s,k)=><li key={k}>{s}</li>)}</ul></details>}</td>
      <td>{f.format}{f.delimiter && <small className="cell-detail">Delimiter · <code>{f.delimiter}</code></small>}
        {f.balance_as_of && <small className="cell-detail">Balance date · {String(f.balance_as_of)}</small>}
        {f.date_order && <small className="cell-detail">{f.date_order}</small>}
        {!!f.headers?.length && <details><summary>Detected columns</summary>{f.headers.join(", ")}</details>}</td>
      <td className="r">{f.accepted??"—"}{f.unit && <small className="cell-detail">{f.unit}</small>}</td><td className="r">{f.rejected??"—"}</td></tr>)}</tbody></table></div>
      {!run.inputs.length && <p className="empty">No file observations recorded for this execution.</p>}</Card>}
    {tab==="Stages" && <Card title="Pipeline stages"><ol className="run-stages">{run.stages.map((s,i)=><li key={s.name+i}>
      <strong>{words(s.name)}</strong><span>{stamp(s.started_at)} · {s.finished_at?stamp(s.finished_at):run.status==="running"?"In progress":"Interrupted"}</span></li>)}</ol>
      {!run.stages.length && <p className="empty">Stage timings are unavailable for this execution.</p>}</Card>}
    {(tab==="API and model" || tab==="Payroll audit") && <Card title={tab==="Payroll audit"?"Payroll write evidence":"API requests and model activity"}>
      <dl className="run-counts">{Object.entries(tab==="Payroll audit"?run.payroll:run.counters).map(([k,v])=><div key={k}><dt>{words(k)}</dt><dd>{v}</dd></div>)}</dl>
      {!Object.keys(tab==="Payroll audit"?run.payroll:run.counters).length && <p className="empty">No counters recorded for this execution.</p>}
      {tab==="Payroll audit" && <div className="table-wrap"><table className="t"><caption>Recorded payroll activity by execution</caption>
        <thead><tr><th>Execution</th><th>Mode</th><th className="r">POST attempts</th><th className="r">Existing adopted</th><th className="r">Confirmed posted</th><th className="r">Distinct receipts</th></tr></thead>
        <tbody>{data?.runs.filter(r=>r.period===run.period && r.trigger!=="legacy" && r.status==="succeeded").map(r=><tr key={r.id}>
          <td><button className="link" onClick={()=>setSelected(r.id)}>{r.id} · {stamp(r.finished_at)}</button></td>
          <td>{r.payroll_mode}</td><td className="r">{r.payroll.post??0}</td><td className="r">{(r.payroll.exists??0)+(r.payroll.adopted_existing??0)}</td>
          <td className="r">{r.payroll.confirmed_posted??"—"}</td><td className="r">{r.payroll.distinct_receipts??"—"}</td></tr>)}</tbody></table></div>}</Card>}
    {tab==="Changes" && <Card title="Compared with the previous execution"><div className="table-wrap"><table className="t">
      <thead><tr><th>Measure</th><th className="r">Previous</th><th className="r">This run</th><th className="r">Change</th></tr></thead>
      <tbody>{run.diff.map(d=><tr key={d.metric}><td>{words(d.metric.replace(/_cents$/,""))}</td><td className="r">{value(d.metric,d.before)}</td><td className="r">{value(d.metric,d.after)}</td>
        <td className="r">{d.delta>0?"+":""}{value(d.metric,d.delta)}</td></tr>)}</tbody></table></div>
      {run.record_changes ? (["absences","exceptions"] as const).map(kind => {
        const changes = run.record_changes![kind];
        return <section key={kind}><h3>{kind === "absences" ? "Absence records" : "Exception records"}</h3>
          <p>{changes.added} added · {changes.removed} {kind === "exceptions" ? "cleared" : "removed"}</p>
          {(["added","removed"] as const).map(direction => {
            const records = direction === "added" ? changes.added_records : changes.removed_records;
            if (!records.length) return null;
            return <details key={direction}><summary>{direction === "added" ? "Added" : kind === "exceptions" ? "Cleared" : "Removed"} records
              {records.reduce((sum,r) => sum + r.occurrences,0) < changes[direction] ? " (first " + records.length + " identities)" : ""}</summary>
              <ul>{records.map((r,i) => <li key={i}><strong>{r.source} · {r.record_ref}</strong>
                <span> {[r.date, r.shift, r.employee_id, r.issue].filter(Boolean).join(" · ")}{r.occurrences > 1 && " × " + r.occurrences}</span></li>)}</ul>
            </details>;
          })}</section>;
      }) : <>
        {run.exception_changes && <p>{run.exception_changes.added} new exceptions · {run.exception_changes.cleared} cleared</p>}
        {run.status === "succeeded" && <p className="small muted">Individual record changes are unavailable for this execution.</p>}
      </>}
      {!run.diff.length && <p className="empty">A comparable earlier execution is required to show changes.</p>}</Card>}
  </>}</div>;
}
