import { createPortal } from "react-dom";
import { useState } from "react";
import type { Ref } from "./api";
import { Drawer, Icon, type OpenRefs } from "./ui";
import "./metric-info.css";

/** Visible affordance inside the same button as the figure. */
export function InfoMark() {
  return <span className="metric-info-mark" aria-hidden="true"><Icon name="info" size={16}/></span>;
}

export function InfoAction({label,onClick}: {label:string;onClick:()=>void}) {
  return <button type="button" className="metric-info-action" aria-label={`How ${label} is calculated`} aria-haspopup="dialog"
    title={`How ${label} is calculated`} onClick={onClick}><InfoMark/></button>;
}

export function MetricHelp({label,value,definition,refs,onOpen}: {
  label:string;value:string|number;definition:string;refs?:Ref[];onOpen?:OpenRefs;
}) {
  const [shown,setShown]=useState(false);
  return <><InfoAction label={label} onClick={()=>setShown(true)}/>
    {shown && createPortal(<Drawer onClose={()=>setShown(false)} head={<><div className="eyebrow">Measure details</div><h2>{label}</h2></>}>
      <div className="measure-reading"><strong>{value}</strong><p>{definition}</p>
        {refs && refs.length > 0 && onOpen && <button type="button" className="link small" onClick={() => onOpen(label+" · contributing records",refs)}>Inspect contributing records</button>}
      </div></Drawer>,document.body)}</>;
}
