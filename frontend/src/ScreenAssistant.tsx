import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ASK_ON_SCREEN, mountAssistant } from "./assistantHost";
import { Chat } from "./Chat";
import type { ChatScreen, RunInfo } from "./api";
import { Icon, type OpenRefs } from "./ui";
import { useScreenScopes } from "./useScreenScope";
import "./screen-assistant.css";

const suggestions: Record<string,string> = {
  overview:"Which finding on this overview should I investigate first?",
  buildings:"Which positions are short on the selected shift?",
  absences:"Which absences in this selection need a payroll decision, and why?",
  billing:"Which shifts account for the unbilled amount in this selection?",
  review:"Which source records explain why this case was held?",
  close:"Which open billing or payroll items support this checklist?",
  quality:"Which records explain the variance in this view?",
  runs:"Which payroll outcomes can be verified for this run?",
  ask:"Which records support this figure?",
};
const fieldLabels:Record<string,string> = {tab:"View",metric:"Metric",building:"Building",date:"Date",shift:"Shift",code:"Code",
  status:"Status",filter:"Filter",reason:"Reason",case_id:"Case",record_ref:"Record",run_id:"Run",posting_id:"Posting",source_filter:"Source"};

function viewDetails(screen:ChatScreen) {
  const fields = Object.assign({}, ...Object.values(screen.scope), screen.scope.review_case, screen.scope.billing_record,
    screen.scope.operational_metric, screen.scope.journey, screen.scope.evidence) as Record<string,unknown>;
  return Object.entries(fieldLabels).flatMap(([key,label])=>{
    const v=fields[key];
    return (typeof v==="string" || typeof v==="number") && !["all","All","all buildings"].includes(String(v))
      ? [{key,label,value:["metric","filter","status","tab"].includes(key)?String(v).replaceAll("_"," "):String(v)}] : [];
  });
}

export function ScreenAssistant({page,label,run,onOpen}:{page:string;label:string;run:RunInfo|null;onOpen:OpenRefs}) {
  const scopes=useScreenScopes();
  const screen:ChatScreen={page:label,period:typeof scopes.runs?.period==="string"?scopes.runs.period:run?.period??null,scope:scopes};
  const details=viewDetails(screen);
  const selected=["record_ref","posting_id","case_id","building","run_id","metric","tab"].map(key=>details.find(d=>d.key===key)).find(Boolean);
  const [host]=useState(()=>document.createElement("div"));
  const [opened,setOpened]=useState(false), [visited,setVisited]=useState(false);
  const [draft,setDraft]=useState({text:"",version:0});
  const launcher=useRef<HTMLButtonElement>(null);
  const panel=useRef<HTMLElement>(null);
  const previousFocus=useRef<HTMLElement|null>(null);
  useLayoutEffect(()=>mountAssistant(host),[host]);
  function open() {
    previousFocus.current=document.activeElement instanceof HTMLElement?document.activeElement:null;
    setVisited(true); setOpened(true);
  }
  function minimize(restore=true) {
    setOpened(false);
    if(restore) requestAnimationFrame(()=>{
      const prior=previousFocus.current;
      (prior?.isConnected && !panel.current?.contains(prior) ? prior : launcher.current)?.focus({preventScroll:true});
    });
  }
  useEffect(()=>{
    function requested(event:Event) {
      const text=(event as CustomEvent<unknown>).detail;
      if(typeof text!=="string") return;
      event.preventDefault(); open(); setDraft(previous=>({text:text.slice(0,2000),version:previous.version+1}));
    }
    window.addEventListener(ASK_ON_SCREEN,requested);
    return ()=>window.removeEventListener(ASK_ON_SCREEN,requested);
  },[]);
  useEffect(()=>{
    if(opened) panel.current?.querySelector<HTMLInputElement>(".ask-bar input")?.focus({preventScroll:true});
  },[opened,draft.version]);
  const evidence=Object.keys(scopes).some(s=>s.startsWith("evidence") || s==="operational_metric");
  const billingLookup=!evidence && page==="billing" && ["unbilled","all"].includes(String(scopes.billing?.filter)) &&
    !scopes.billing?.ids_limited && !scopes.billing_record;
  const runLookup=!evidence && page==="runs" && !!scopes.runs?.run_id;
  const suggested=evidence?"How was this figure calculated, and which records support it?"
    :page==="billing" && !billingLookup?"Which records account for the shifts in this view?":suggestions[page];
  return createPortal(<div className="screen-assistant">
    <section ref={panel} id="screen-assistant-panel" hidden={!opened} className="assistant-panel" role="region" aria-label="Screen assistant"
      onKeyDown={e=>{if(e.key==="Escape"){e.preventDefault();e.stopPropagation();minimize();}}}>
      <header className="assistant-top"><span className="assistant-symbol"><Icon name="chat" size={19}/></span>
        <h2>Screen assistant</h2><button type="button" aria-label="Minimize assistant" onClick={()=>minimize()}><span aria-hidden="true">−</span></button></header>
      <details className="assistant-scope" key={page}><summary><span>Current view</span><strong>{label}</strong>
        {selected && <span className="assistant-site" translate="no">{selected.key==="case_id"?"Case ":""}{selected.value}</span>}
        <span className="scope-more" aria-hidden="true">⌄</span></summary>
        <dl>{screen.period && <div><dt>Period</dt><dd>{screen.period}</dd></div>}
        {details.map(d=><div key={d.key}><dt>{d.label}</dt><dd translate="no">{d.value}</dd></div>)}</dl></details>
      {visited && <Chat run={run} screen={screen} suggested={suggested} lookup={billingLookup?"unbilled_postings":runLookup?"payroll_receipts":undefined}
        initialQuestion={draft.text} draftVersion={draft.version}
        onOpen={(title,refs,proof)=>{minimize(false);onOpen(title,refs,proof);}}/>}
    </section>
    {!opened && <button ref={launcher} className="assistant-launcher" type="button" aria-label="Ask about this screen" aria-controls="screen-assistant-panel"
      aria-expanded={false} onClick={open}><Icon name="chat" size={20}/><span>Ask this screen</span></button>}
  </div>,host);
}
