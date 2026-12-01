import { useRef, useState } from "react";
import { ScreenScope } from "./useScreenScope";
import { Card, money, OpenRefs, PageHead, SourcesLink } from "./ui";
import { Loadable, useLoad } from "./useLoad";
import type { Ref } from "./api";
import "./month-end.css";

export async function readJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  }
  return response.json();
}

type Item = {key:string; kind:string; title:string; detail:string; route:string; refs:Ref[];
  state:"open"|"complete"; note:string; amount?:number|null; document?:string};
type Close = {period:string|null; run_id:number|null; items:Item[]};
export const loadClose = () => readJson<Close>("/api/close");

export function MonthEnd({ onOpen }: {onOpen:OpenRefs}) {
  const state = useLoad(loadClose);
  const [filter,setFilter] = useState("open");
  const [editing,setEditing] = useState<string|null>(null);
  const [note,setNote] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const opener = useRef<HTMLButtonElement|null>(null);
  function dismissEdit() {
    setEditing(null); setNote(""); setError("");
    requestAnimationFrame(()=>opener.current?.focus());
  }
  async function save(item: Item, runId: number|null, complete: boolean) {
    setBusy(true); setError("");
    try {
      await readJson("/api/close/"+item.key, {method:"PUT",headers:{"content-type":"application/json"},
        body:JSON.stringify({run_id:runId,complete,note:note.trim()})});
      setEditing(null); setNote(""); state.reload();
    } catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  return <div className="task-page month-end"><PageHead title="Month close">
    {state.data?.period} · Payroll decisions, billing documents and master-data follow-up
  </PageHead><Loadable state={state} what="month-end tasks">{data => {
    const open = data.items.filter(i=>i.state==="open").length;
    const shown=data.items.filter(i=>filter==="all" || i.state===filter);
    return <Card title="Close checklist" sub={`${open} open · ${data.items.length-open} follow-ups completed`}>
      <ScreenScope section="month_close" fields={{ status: filter, visible_count: shown.length, open_count: open,
        selected_item: shown.find(item => item.key === editing)?.key, period: data.period, snapshot_id: data.run_id }}/>
      <nav className="register-tabs" aria-label="Close checklist status">{["open","complete","all"].map(key=>
        <button key={key} aria-pressed={filter===key} onClick={()=>setFilter(key)}>{key==="open"?"Open":key==="complete"?"Completed":"All tasks"}</button>)}</nav>
      {error && <p role="alert">{error} <button className="link small" onClick={()=>{setEditing(null);setError("");state.reload();}}>Refresh checklist</button></p>}
      <div className="close-items">{shown.map(item=><article className="close-item" key={item.key}>
        <div><small>{item.kind}</small><h3>{item.title}</h3><p>{item.detail}</p>
          {item.state==="complete" && <p><strong>Follow-up completed</strong> · {item.note}</p>}</div>
        <div className="close-amount">{item.amount!=null && money(item.amount)}</div>
        <div className="close-actions"><a className="link" href={item.route}>{item.kind==="Payroll review"?"Review case":item.kind==="Coverage billing"?"Open billing":"Investigate"}</a>
          {item.document && <a className="link" target="_blank" rel="noreferrer" href={item.document}>Client note</a>}
          <SourcesLink title={item.kind+" · "+item.title} refs={item.refs} onOpen={onOpen}/>
          {item.kind!=="Payroll review" && <button className="btn ghost sm" disabled={busy} onClick={event=>{
            opener.current=event.currentTarget; setEditing(item.key); setNote(item.note); setError("");
          }}>{item.state==="complete"?"Reopen follow-up":"Record follow-up"}</button>}
        </div>
        {editing===item.key && <form className="close-form" onKeyDown={event=>{if(event.key==="Escape" && !busy){event.preventDefault();dismissEdit();}}} onSubmit={e=>{e.preventDefault();void save(item,data.run_id,item.state!=="complete");}}>
          <label>Action taken<textarea aria-label="Action taken" autoFocus maxLength={500} value={note} onChange={e=>setNote(e.target.value)}
            placeholder="For example, sent the backup note to accounts receivable."/></label>
          <small>Completion tracks the operator’s work. Billing and payroll figures update from their source systems.</small>
          <div><button className="btn" disabled={busy || (item.state!=="complete" && !note.trim())}>{item.state==="complete"?"Reopen":"Complete follow-up"}</button>
          <button type="button" className="btn ghost" disabled={busy} onClick={dismissEdit}>Cancel</button></div></form>}
      </article>)}</div>
      {!shown.length && <p className="empty">No {filter==="all"?"":filter==="open"?"open":"completed"} tasks for this selection.</p>}
    </Card>;
  }}</Loadable></div>;
}
