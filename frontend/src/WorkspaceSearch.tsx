import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Icon, OpenRefs, shortDate } from "./ui";
import { useLoad } from "./useLoad";

type Match = { label: string; detail: string; icon: string; key: string; open: () => void };
export function WorkspaceSearch({ pages, onClose, onBuilding, onJourney, onOpen }: {
  pages: {page:string; label:string; icon:string}[]; onClose: () => void;
  onBuilding: (name:string) => void; onJourney: (id:number) => void; onOpen: OpenRefs;
}) {
  const modal = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const buildings = useLoad(api.buildings);
  const absences = useLoad(api.absences);
  const coverage = useLoad(api.coverage);
  useEffect(() => {
    const node = modal.current!;
    const previous = document.activeElement;
    node.showModal();
    input.current?.focus();
    return () => { node.close(); if (previous instanceof HTMLElement && previous.isConnected) previous.focus(); };
  }, []);
  const groups: {name:string; items:Match[]}[] = [];
  const query = text.trim().toLowerCase();
  const add = (name:string, items:Match[]) => {
    const matching = items.filter(i => query.split(/\s+/).every(word => (i.label+" "+i.detail).toLowerCase().includes(word))).slice(0,12);
    if (matching.length) groups.push({name,items:matching});
  };
  add("Pages",pages.map(p => ({label:p.label,detail:"",icon:p.icon,key:p.page,open:()=>{location.hash="/"+p.page;}})));
  if (query) {
    add("Buildings",(buildings.data ?? []).map(b => ({label:b.name,detail:b.client,icon:"building",key:b.name,open:()=>onBuilding(b.name)})));
    add("Payroll records",(absences.data ?? []).map(a => ({label:a.employee_name ?? a.source_ref,detail:[a.building,shortDate(a.date),a.code,a.source_ref].filter(Boolean).join(" · "),icon:"payroll",key:String(a.id),open:()=>onJourney(a.id)})));
    add("Dispatch and invoices",(coverage.data ?? []).map(c => ({label:c.posting_id,detail:[c.building,c.covering_name,c.invoice_ref].filter(Boolean).join(" · "),icon:"billing",key:c.posting_id,
      open:()=>onOpen(c.building+" · "+c.posting_id,[{source:"dispatch_posting",ref:c.posting_id},...(c.invoice_ref?[{source:"invoice_line",ref:c.invoice_ref}]:[])])})));
  }
  const loading = buildings.loading || absences.loading || coverage.loading;
  const missing = [buildings,absences,coverage].some(s => s.error);
  return <dialog ref={modal} className="workspace-search" aria-label="Search workspace" onCancel={e=>{e.preventDefault();onClose();}}
    onKeyDown={e=>{
      if(e.key!=="ArrowDown" && e.key!=="ArrowUp") return;
      const results=Array.from(modal.current!.querySelectorAll<HTMLButtonElement>(".search-result"));
      if(!results.length) return;
      e.preventDefault();
      const index=results.indexOf(document.activeElement as HTMLButtonElement);
      if(index===0 && e.key==="ArrowUp") input.current?.focus();
      else results[Math.min(results.length-1,Math.max(0,index+(e.key==="ArrowDown"?1:-1)))].focus();
    }}>
    <header><Icon name="search" /><input ref={input} aria-label="Search pages and records" value={text} onChange={e=>setText(e.target.value)} placeholder="Search pages, buildings, employees or record IDs"/><button onClick={onClose} aria-label="Close search">Esc</button></header>
    <div className="search-body">
      {groups.map(g=><section key={g.name}><h2>{g.name}</h2>{g.items.map(i=><button className="search-result" key={i.key} onClick={()=>{onClose();i.open();}}><Icon name={i.icon}/><span><strong>{i.label}</strong>{i.detail && <small>{i.detail}</small>}</span><Icon name="arrow" size={13}/></button>)}</section>)}
      {!groups.length && !loading && <p>No matches for “{text}”.</p>}
      {query && loading && <p role="status">Searching records…</p>}
      {query && missing && <p role="status">Some record sources are unavailable.</p>}
    </div>
  </dialog>;
}
