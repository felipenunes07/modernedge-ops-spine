import { useState } from "react";
import { ScreenScope, searchResults } from "./useScreenScope";
import { api, type Absence, type KpiRow, type OperationalProof, type Ref } from "./api";
import { sourceName } from "./Absences";
import { MetricGuide } from "./MetricGuide";
import { Journey } from "./Journey";
import { SourcePanel } from "./SourcePanel";
import { Drawer, pct, shortDate, type OpenRefs } from "./ui";
import { Loadable, useLoad } from "./useLoad";
import "./operational-evidence.css";

type Metric = OperationalProof["metric"];
type PostingGroup = "Eligible" | "Filled" | "Unfilled" | "Cancelled";
const format = (count: number) => count.toLocaleString("en-US");
const sourceKey = (ref: Ref) => JSON.stringify([ref.source, ref.ref]);
const shiftName = (shift?: string | null) => shift === "D" || shift === "DAY" ? "Day" : shift === "N" || shift === "NIGHT" ? "Night" : (shift || "");
const textMatch = (query: string, fields: (string | null | undefined)[]) =>
  query.trim().toLowerCase().split(/\s+/).every(word => fields.join(" ").toLowerCase().includes(word));

function counts(row: KpiRow, metric: Metric): [number, number] {
  const f = row.figures;
  return metric === "callout_rate" ? [f.callout_shifts, f.scheduled_shifts] : [f.filled_postings, f.postings];
}

function RosterContributions({ rows, period, onOpen }: { rows: KpiRow[]; period?: string; onOpen: OpenRefs }) {
  const evidence = useLoad(api.scheduledShifts);
  return <div className="op-rosters"><p>Each scheduled weekday counts once for a permanent employee in their assigned building on that date.</p>
    {rows.map(row => {
      const refs = row.refs.scheduled_shifts ?? [];
      return <div key={row.building} className="op-roster-row">
        <div><strong translate="no">{row.building}</strong><small>{format(row.figures.scheduled_shifts)} scheduled shifts</small></div>
        {refs.length ? <button className="link small" onClick={() => onOpen(row.building + " · employees contributing scheduled shifts", refs)}>
          {format(refs.length)} roster {refs.length === 1 ? "record" : "records"}</button> : <small>No roster references</small>}
      </div>;
    })}
    <Loadable state={evidence} what="scheduled employee-days">{buildings => rows.map(row => {
      const detail = buildings.find(b => b.building === row.building);
      const counted = new Set((row.refs.scheduled_shifts ?? []).map(ref => ref.ref));
      if (!detail || (period && detail.period !== period) || detail.scheduled_shifts !== row.figures.scheduled_shifts ||
          detail.employees.filter(e => e.counted).length !== counted.size ||
          detail.employees.some(e => e.counted && !counted.has(e.employee_id))) {
        return <p className="small muted" key={row.building}>The employee-day breakdown is unavailable for the displayed {row.building} figure.</p>;
      }
      return <details className="op-breakdown" key={row.building} open={rows.length === 1}>
        <summary>{row.building} · contributions by employee</summary>
        <p>{format(detail.documented_shifts)} of {format(detail.scheduled_shifts)} scheduled shifts traced to assigned roster dates.
          {!detail.reconciled && " The available roster or source records do not fully explain this figure."}</p>
        <ul className="op-records">{detail.employees.map(person => <li key={person.employee_id}>
          <div><strong>{person.name || person.employee_id}</strong><small>{[person.employee_id, shiftName(person.shift)].filter(Boolean).join(" · ")}</small>
            {person.dates.length ? <details><summary>{format(person.dates.length)} assigned {person.dates.length === 1 ? "weekday" : "weekdays"}</summary>
              <p>{person.dates.map(shortDate).join(" · ")}</p></details> : <small>No assigned dates in the stored shift roster.</small>}
            {!person.counted && <small>Assignment has no matching contributor reference in this KPI.</small>}
          </div>
          {person.refs.length ? <button type="button" className="link small" onClick={() => onOpen(
            row.building + " · " + person.employee_id + " · schedule evidence", person.refs)}>
            {person.refs.some(ref => ref.source === "paf") ? "Assignment sources" : "Roster source"}</button> : <small>Source unavailable</small>}
        </li>)}</ul>
      </details>;
    })}</Loadable>
  </div>;
}

function CalloutRecords({ rows, onOpen, onJourney }: { rows: KpiRow[]; onOpen: OpenRefs; onJourney: (id: number) => void }) {
  const records = useLoad(api.absences);
  const [query,setQuery] = useState("");
  const contributions = rows.flatMap(row => {
    const grouped = new Map<string, { building:string; ref:Ref; occurrences:number }>();
    for (const ref of row.refs.callout_shifts ?? []) {
      const key = sourceKey(ref);
      const hit = grouped.get(key);
      if (hit) hit.occurrences++;
      else grouped.set(key, { building:row.building, ref, occurrences:1 });
    }
    return [...grouped.values()];
  });
  return <Loadable state={records} what="absence records">{absences => {
    const candidates = new Map<string, Absence[]>();
    for (const a of absences) {
      const key = JSON.stringify([a.building, a.source, a.source_ref]);
      const group = candidates.get(key);
      if (group) group.push(a);
      else candidates.set(key,[a]);
    }
    const selected = contributions.map(item => {
      const group = candidates.get(JSON.stringify([item.building,item.ref.source,item.ref.ref])) ?? [];
      const absence = item.occurrences === 1 && group.length === 1 ? group[0] : undefined;
      return { ...item, absence, associated:group };
    }).filter(item => textMatch(query,[item.building,item.ref.ref,sourceName(item.ref.source),
      ...item.associated.flatMap(a => [a.employee_name,a.employee_id,a.date,a.code,a.kind])]))
      .sort((a,b) => (b.absence?.date ?? "").localeCompare(a.absence?.date ?? "") || a.building.localeCompare(b.building) || a.ref.ref.localeCompare(b.ref.ref));
    const num = selected.reduce((s,r) => s + r.occurrences,0);
    return <>
      <ScreenScope section="callout_evidence" fields={{ ...searchResults(query, selected, "matching_refs", item => item.ref.source + ":" + item.ref.ref), counted_shifts: num }}/>
      <div className="op-filters"><label>Search reports<input type="search" placeholder="Employee, site, date or code" value={query} onChange={e => setQuery(e.target.value)}/></label></div>
      <p className="op-count" role="status">{format(num)} counted {num === 1 ? "shift" : "shifts"} · {format(selected.length)} contributing {selected.length === 1 ? "report" : "reports"}</p>
      <ul className="op-records">{selected.map(item => {
        const a = item.absence;
        return <li key={JSON.stringify([item.building,item.ref.source,item.ref.ref])}>
          <div><strong>{a?.employee_name || sourceName(item.ref.source)}</strong>
            <small>{[item.building, a?.date && shortDate(a.date), shiftName(a?.shift), a?.code].filter(Boolean).join(" · ")}</small>
            <small>{sourceName(item.ref.source)} · {item.ref.ref}{item.occurrences > 1 && " · " + item.occurrences + " counted shifts"}</small></div>
          <div className="op-actions">{!a && item.associated.length > 0 && <details className="op-case-list">
            <summary>{item.associated.length} related {item.associated.length === 1 ? "case" : "cases"}</summary>
            {item.associated.map(entry => <button type="button" className="link small" key={entry.id} onClick={()=>onJourney(entry.id)}>
              Case {entry.id} · {entry.employee_name || "Worker unconfirmed"} · {entry.date ? shortDate(entry.date) : "Date unknown"}
            </button>)}</details>}{a && <button className="link small" onClick={() => onJourney(a.id)}>Case {a.id}</button>}
            <button className="link small" aria-label={`Original report ${item.ref.ref}`} onClick={() => onOpen(item.building + " · " + sourceName(item.ref.source),[item.ref])}>Original report</button></div>
        </li>;
      })}</ul>
      {!selected.length && <p className="empty">{query ? "No contributing reports match this search." : "No contributing call-out reports for this scope."}</p>}
    </>;
  }}</Loadable>;
}

function DispatchRecords({ rows, period, initial, onOpen }: { rows: KpiRow[]; period?: string; initial?: OperationalProof["initial"]; onOpen: OpenRefs }) {
  const result = useLoad(api.coverage);
  const [group,setGroup] = useState<PostingGroup>(initial === "unfilled" ? "Unfilled" : "Eligible");
  const [query,setQuery] = useState("");
  const [reason,setReason] = useState("");
  return <Loadable state={result} what="dispatch postings">{all => {
    const byId = new Map(all.map(row => [row.posting_id,row]));
    const buildings = new Set(rows.map(row => row.building));
    const entries = rows.flatMap(row => {
      const filled = row.refs.filled_postings ? new Set(row.refs.filled_postings.map(r => r.ref)) : null;
      return (row.refs.fill_rate ?? []).map(ref => ({ ref, building:row.building, posting:byId.get(ref.ref), bucket:filled ? (filled.has(ref.ref) ? "Filled" : "Unfilled") : byId.has(ref.ref) ? (byId.get(ref.ref)?.status === "FILLED" ? "Filled" : "Unfilled") : "Unknown" }));
    });
    const included = new Set(entries.map(entry => entry.ref.ref));
    const cancelled = all.filter(posting => posting.status === "CANCELLED" && !included.has(posting.posting_id) && buildings.has(posting.building) && (!period || posting.date.slice(0,7) === period))
      .map(posting => ({ ref:{source:"dispatch_posting",ref:posting.posting_id}, building:posting.building, posting, bucket:"Cancelled" }));
    const grouped = { Eligible:entries, Filled:entries.filter(x=>x.bucket === "Filled"), Unfilled:entries.filter(x=>x.bucket === "Unfilled"), Cancelled:cancelled };
    const reasons = [...new Set([...entries,...cancelled].map(e=>e.posting?.reason).filter((x):x is string=>Boolean(x)))].sort();
    const shown = grouped[group].filter(({ ref,building,posting }) => (!reason || posting?.reason === reason) &&
      textMatch(query,[ref.ref,building,posting?.date,posting?.covering_name,posting?.reason,posting?.status,posting?.absent_employee_id]))
      .sort((a,b)=>(b.posting?.date ?? "").localeCompare(a.posting?.date ?? "") || a.ref.ref.localeCompare(b.ref.ref));
    return <>
      <ScreenScope section="dispatch_evidence" fields={{ status: group, reason,
        ...searchResults(query, shown, "matching_posting_ids", entry => entry.ref.ref) }}/>
      <nav className="op-tabs" aria-label="Posting status">{(["Eligible","Filled","Unfilled","Cancelled"] as const).map(k =>
        <button key={k} aria-pressed={group === k} onClick={()=>setGroup(k)}>{k} <b>{grouped[k].length}</b></button>)}</nav>
      <div className="op-filters"><label>Search postings<input type="search" placeholder="Posting, worker, site or date" value={query} onChange={e=>setQuery(e.target.value)}/></label>
        <label>Reason<select aria-label="Reason" value={reason} onChange={e=>setReason(e.target.value)}><option value="">All reasons</option>
          {reasons.map(r=><option key={r} value={r}>{r.toLowerCase().replaceAll("_"," ")}</option>)}</select></label></div>
      <p className="op-count" role="status">{format(shown.length)} {shown.length === 1 ? "posting" : "postings"}{group === "Cancelled" ? " · excluded from the rate" : " · included in the denominator"}</p>
      <ul className="op-records">{shown.map(({ref,building,posting,bucket})=><li key={ref.ref}><div>
        <strong>{ref.ref} <span>{posting?.status ? posting.status.toLowerCase() : bucket}</span></strong>
        <small>{[building,posting?.date && shortDate(posting.date),shiftName(posting?.shift)].filter(Boolean).join(" · ")}</small>
        <small>{[posting?.reason.toLowerCase(),posting?.covering_name].filter(Boolean).join(" · ") || (posting ? "" : "Posting details unavailable")}</small>
      </div><button className="link small" aria-label={`Open dispatch posting ${ref.ref}`} onClick={()=>onOpen(building+" · "+ref.ref,[ref])}>Source</button></li>)}</ul>
      {!shown.length && <p className="empty">No postings match this selection.</p>}
    </>;
  }}</Loadable>;
}

export function OperationalEvidence({ proof, period, onClose }: { proof: OperationalProof; period?: string; onClose: () => void }) {
  const data = useLoad(async () => {
    const snapshot = await api.kpis();
    if (proof.metric !== "fill_rate" || snapshot.buildings.every(r => Number.isInteger(r.figures.filled_postings) && Number.isInteger(r.figures.postings))) return snapshot;
    const coverage = await api.coverage();
    const postings = new Map(coverage.map(p => [p.posting_id,p]));
    const buildings = snapshot.buildings.map(row => {
      if (Number.isInteger(row.figures.filled_postings) && Number.isInteger(row.figures.postings)) return row;
      const eligible = row.refs.fill_rate;
      if (!eligible || eligible.some(ref => !postings.get(ref.ref)?.status)) return row;
      const filled = eligible.filter(ref => postings.get(ref.ref)?.status === "FILLED");
      return { ...row, figures:{...row.figures, filled_postings:filled.length, postings:eligible.length}, refs:{...row.refs, filled_postings:filled} };
    });
    return {...snapshot,buildings};
  },[proof.metric]);
  const [site,setSite] = useState(proof.building ?? "");
  const [scheduled,setScheduled] = useState(proof.initial === "scheduled");
  const [journey,setJourney] = useState<number | null>(null);
  const [source,setSource] = useState<{title:string;refs:Ref[]} | null>(null);
  const open: OpenRefs = (title,refs) => setSource({title,refs});
  const callout = proof.metric === "callout_rate";
  const month = period ? new Date(period+"-15T12:00:00").toLocaleDateString("en-US",{month:"long",year:"numeric"}) : "Current service month";
  return <Drawer wide onClose={onClose} head={<><div className="eyebrow">{month}</div><h2>{callout ? "Call-out rate" : "Dispatch fill rate"}</h2></>}>
    <Loadable state={data} what="the KPI breakdown">{d => {
      const rows = site ? d.buildings.filter(row=>row.building===site) : d.buildings;
      const totals = rows.reduce(([x,y],row)=>{ const [a,b]=counts(row,proof.metric); return [x+a,y+b]; },[0,0]);
      const [top,base] = totals;
      const known = Number.isInteger(top) && Number.isInteger(base) && (!site || rows.length > 0);
      const numerator = callout ? "call-out shifts" : "filled postings", denominator = callout ? "scheduled shifts" : "eligible postings";
      return <div className="op-evidence">
        <ScreenScope section="operational_metric" fields={{ metric: proof.figure ?? proof.metric, building: site || "All buildings",
          tab: callout ? scheduled ? "Scheduled shifts" : "Counted call-outs" : "Dispatch postings", period,
          numerator: known ? top : undefined, denominator: known ? base : undefined }}/>
        <label className="op-scope">Building<select aria-label="Building" value={site} onChange={e=>setSite(e.target.value)}>
          <option value="">All buildings</option>{site && !rows.length && <option value={site}>{site}</option>}
          {d.buildings.map(r=><option key={r.building} value={r.building} translate="no">{r.building}</option>)}</select></label>
        <div className="op-formula"><strong>{!known ? "Unavailable" : base ? pct(top/base) : (callout ? "No scheduled shifts" : "No eligible postings")}</strong>
          <span>{known ? `${format(top)} ${numerator} ÷ ${format(base)} ${denominator}` : "The stored run does not contain the counts for this scope."}</span></div>
        <p className="op-definition">{callout ? "Identified, non-rejected call-outs count on employed weekdays for permanent staff, at the building assigned on the absence date." :
          "A filled posting counts once. The denominator includes all non-cancelled call-out, vacation and other dispatch postings for these buildings."}</p>
        <MetricGuide metric={proof.figure ?? proof.metric} scope={site || "All buildings"} period={period}
          status={!known ? {label:"Unavailable",detail:"The recorded counts are missing for this scope."} : base===0 && !["scheduled_shifts","callout_shifts"].includes(proof.figure ?? "") ? {label:"Unavailable",detail:"A zero denominator leaves the rate undefined."} : undefined}
          value={!known ? "Unavailable" : proof.figure === "scheduled_shifts" ? format(base) : proof.figure === "callout_shifts" ? format(top) : base ? pct(top/base) : "Undefined"}/>
        {!site && rows.length > 0 && <details className="op-breakdown"><summary>Breakdown by building</summary><table className="t"><thead><tr><th>Building</th><th className="r">{callout ? "Call-outs" : "Filled"}</th><th className="r">{callout ? "Scheduled" : "Eligible"}</th><th className="r">Rate</th></tr></thead>
          <tbody>{rows.map(row=>{const [a,b]=counts(row,proof.metric);return <tr key={row.building}><td><button className="link small" onClick={()=>setSite(row.building)}>{row.building}</button></td>
            <td className="r">{Number.isInteger(a)?format(a):"—"}</td><td className="r">{Number.isInteger(b)?format(b):"—"}</td><td className="r">{b && Number.isInteger(a)?pct(a/b):"—"}</td></tr>;})}</tbody></table></details>}
        {callout ? <>
          <nav className="op-tabs" aria-label="Call-out evidence"><button aria-pressed={!scheduled} onClick={()=>setScheduled(false)}>Counted call-outs</button>
            <button aria-pressed={scheduled} onClick={()=>setScheduled(true)}>Scheduled shifts</button></nav>
          {scheduled ? <RosterContributions rows={rows} period={period} onOpen={open}/> : <CalloutRecords rows={rows} onOpen={open} onJourney={setJourney}/>}
        </> : <DispatchRecords key={site} rows={rows} period={period} initial={proof.initial} onOpen={open}/>}
      </div>;
    }}</Loadable>
    {journey !== null && <Journey id={journey} onClose={()=>setJourney(null)} onOpen={open}/>}
    {source && <SourcePanel title={source.title} refs={source.refs} period={period} onClose={()=>setSource(null)}/>}
  </Drawer>;
}
