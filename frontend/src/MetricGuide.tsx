import { api, type FigureKey, type FigureProof, type Ref, type SourceRecord, type Tie } from "./api";
import { money, pct } from "./ui";
import { Loadable, useLoad } from "./useLoad";
import { OfficialDefinition } from "./OfficialDefinition";
import { ArCalculation } from "./ArCalculation";
import type { OpenRefs } from "./ui";
import "./metric-guide.css";
import { ASK_ON_SCREEN } from "./assistantHost";

const names: Record<FigureKey, string> = {
  contracted_headcount: "Contracted posts", active_headcount: "Active headcount", headcount_variance: "Staffing gap",
  scheduled_shifts: "Scheduled shifts", callout_shifts: "Call-out shifts", callout_rate: "Call-out rate", fill_rate: "Dispatch fill rate",
  overtime_hours: "Overtime hours", overtime_dollars: "Overtime wages", revenue: "Revenue", labor_cost: "Labor cost",
  gross_margin: "Gross margin dollars", gross_margin_pct: "Gross margin percentage", unbilled_coverage_count: "Unbilled shifts",
  unbilled_coverage_dollars: "Unbilled coverage value", ar_aging: "Open receivables",
};

const amountKeys = new Set<FigureKey>(["overtime_dollars","revenue","labor_cost","gross_margin","unbilled_coverage_dollars","ar_aging"]);
const number = (v: unknown) => (typeof v === "number" || (typeof v === "string" && v.trim())) && Number.isFinite(Number(v)) ? Number(v) : null;

export function displayFigure(metric: FigureKey, raw: unknown) {
  const value = number(raw);
  if (value === null) return metric === "labor_cost" ? "Pending allocation" : "Unavailable";
  if (amountKeys.has(metric)) return money(value);
  if (["gross_margin_pct","fill_rate","callout_rate"].includes(metric)) return pct(value);
  return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

export function AskEvidence({ subject, scope, period, value, records }: { subject: string; scope?: string; period?: string; value?: string; records?: Ref[] }) {
  const context = [scope, period].filter(Boolean).join(" · ");
  const example = records?.slice(0, 3).map(ref => ref.source + ":" + ref.ref).join(", ");
  const question = value === undefined
    ? `What do the linked records show about ${subject}${context ? " (" + context + ")" : ""}?${example ? " Refer to " + example + "." : ""}`
    : `How was ${subject.toLowerCase()} of ${value} calculated for ${context || "the current service period"}? Show the inputs and cite the contributing records.`;
  return <a className="metric-ask" href={"#/ask/" + encodeURIComponent(question.slice(0,2000))} onClick={e=>{
    if (e.ctrlKey || e.shiftKey || e.altKey || e.metaKey) return;
    const handled = !window.dispatchEvent(new CustomEvent(ASK_ON_SCREEN,{detail:question,cancelable:true}));
    if (handled) e.preventDefault();
  }}>{value === undefined ? "Ask about these records" : "Ask about this number"}</a>;
}

export type EvidenceStatus = { label: string; detail: string };

const evidenceMethod: Record<FigureKey,string> = {
  contracted_headcount:"Contract-derived", active_headcount:"Roster-derived", headcount_variance:"Calculated",
  scheduled_shifts:"Roster-derived", callout_shifts:"Record-derived", callout_rate:"Calculated from case and roster records",
  fill_rate:"Calculated from dispatch records", overtime_hours:"Calculated from overtime postings",
  overtime_dollars:"Calculated from overtime postings", revenue:"Invoice-register derived", labor_cost:"Ledger-derived",
  gross_margin:"Calculated from invoice and ledger records", gross_margin_pct:"Calculated from invoice and ledger records",
  unbilled_coverage_count:"Record-matched", unbilled_coverage_dollars:"Contract-calculated", ar_aging:"Ledger-derived",
};

export function reconciliationStatus(proof: FigureProof, tie?: Tie): EvidenceStatus | undefined {
  if (proof.metric !== "revenue" || proof.building || proof.scope || tie?.check !== "revenue" || tie.scope !== "all buildings" || !tie.exact) return;
  const selected=number(proof.value), left=number(tie.left), right=number(tie.right), diff=number(tie.diff);
  if (selected===null || left===null || right===null || diff===null || Math.round(selected*100)!==Math.round(left*100)) return;
  const matched=tie.ok && diff===0 && Math.round(left*100)===Math.round(right*100);
  return matched ? {label:"Reconciled",detail:"The recorded all-building revenue check matched the service-month invoice register to the cent."}
    : {label:"Reconciliation difference",detail:"The recorded all-building revenue check has a difference of " + money(diff) + "."};
}

export function MetricGuide({ metric, scope, period, value, status, onRecords }: { metric: FigureKey; scope?: string; period?: string; value: string; status?: EvidenceStatus; onRecords?: () => void }) {
  const state = useLoad(api.definitions);
  return <section className="metric-guide" aria-label="Metric methodology">
    <header><h3>How this is measured</h3><AskEvidence subject={names[metric]} scope={scope ?? "All buildings"} period={period} value={value}/></header>
    <div className="metric-evidence-status" role="group" aria-label="Evidence status"><small>Evidence status</small><strong>{status?.label ?? evidenceMethod[metric]}</strong>
      <span>{[scope || "All buildings",period].filter(Boolean).join(" · ")}</span>{status?.detail && <p>{status.detail}</p>}</div>
    <Loadable state={state} what="the metric definition">{catalog => {
      const info = catalog.metrics[metric];
      if (!info) return <p className="small muted">The definitions catalog has no entry for this figure.</p>;
      const decision = /^\/api\/definitions\/decisions\/[a-z0-9-]+$/.test(info.decision_url);
      return <dl>
        <div className="metric-definition"><dt>{info.official ? "Client definition" : "Methodology"}</dt><dd>{info.official ? <OfficialDefinition text={info.definition}/> : info.definition}<small>{catalog.document}</small></dd></div>
        <div><dt>Formula</dt><dd>{info.formula}</dd></div>
        <div><dt>Evidence basis</dt><dd>{info.basis}<small>{info.sources.join(" · ")}</small>{onRecords && <button type="button" className="link small" onClick={onRecords}>Inspect contributing records</button>}</dd></div>
        <div><dt>Decision</dt><dd>{info.decision}{decision && <a href={info.decision_url} target="_blank" rel="noreferrer">Decision log · {info.decision_heading}<span className="sr-only"> (opens a new tab)</span></a>}</dd></div>
      </dl>;
    }}</Loadable>
  </section>;
}

function OvertimeInputs({ proof, refs }: { proof: FigureProof; refs: Ref[] }) {
  const state = useLoad(api.coverage);
  return <Loadable state={state} what="overtime posting inputs">{all => {
    const byId = new Map(all.map(row => [row.posting_id, row]));
    const rows = refs.filter(r => r.source === "dispatch_posting").map(r => byId.get(r.ref));
    const dollars = proof.metric === "overtime_dollars";
    const values = rows.map(r => number(dollars ? r?.overtime_dollars : r?.calculation?.hours));
    const missing = rows.some(r => !r || r.fill_type !== "OT" || r.status !== "FILLED") || values.includes(null);
    if (missing) return <p className="small muted">Some referenced postings or overtime inputs are unavailable.</p>;
    const sum = values.reduce<number>((total, v) => total + Math.round(v! * 100), 0) / 100;
    const expected = number(proof.value);
    return <><p className="metric-equation">{rows.length} overtime {rows.length === 1 ? "posting" : "postings"} · sum of {dollars ? "posted overtime wages" : "coverage hours"} = <b>{displayFigure(proof.metric, sum)}{dollars ? "" : " hours"}</b></p>
      {expected !== null && Math.round(expected * 100) !== Math.round(sum * 100) && <p className="warn small">These posting inputs differ from the selected figure.</p>}
      {rows.length > 0 && <details><summary>Posting calculations</summary><ul className="metric-parts">{rows.map((r,i) => {
        const rate = number(r?.base_rate), mult = number(r?.calculation?.multiplier), hours = number(r?.calculation?.hours);
        return <li key={r!.posting_id}><b>{r!.posting_id}</b><span>{dollars && rate !== null && mult !== null && hours !== null ? hours + " h × " + money(rate) + "/h × " + mult + " = " : ""}{displayFigure(proof.metric, values[i])}{dollars ? "" : " hours"}</span></li>;
      })}</ul></details>}</>;
  }}</Loadable>;
}

export function FigureCalculation({ proof, refs, records, onOpen }: { proof: FigureProof; refs: Ref[]; records: Map<string,SourceRecord> | null; onOpen: OpenRefs }) {
  const {metric, value, figures} = proof;
  const shown = displayFigure(metric, value);
  let equation = "";
  if (metric === "headcount_variance" && figures) equation = `${figures.active_headcount} active staff − ${figures.contracted_headcount} contracted posts = ${shown}`;
  if (metric === "active_headcount") equation = `${refs.filter(r => r.source === "employee").length} distinct permanent roster records linked at period end`;
  if (metric === "contracted_headcount" && records) {
    const posts = [...records.values()].find(r => r.source === "contract")?.data.posts_on_period_end;
    if (Array.isArray(posts) && posts.length === 2 && posts.every(v => number(v) !== null)) equation = `${posts[0]} day posts + ${posts[1]} night posts = ${Number(posts[0]) + Number(posts[1])}`;
  }
  if (metric === "labor_cost" && number(value) === null) equation = "The ledger department serves multiple buildings. Building labor is withheld until an allocation is available.";
  if (["revenue","labor_cost"].includes(metric) && records && number(value) !== null) {
    const type = metric === "revenue" ? "invoice_line" : "gl_line";
    const items = refs.filter(r=>r.source === type);
    const amounts = items.map(r=>number(records.get(JSON.stringify([r.source,r.ref]))?.data.amount));
    if (amounts.includes(null)) equation = "Some linked source amounts are unavailable.";
    else {
      const total = amounts.reduce<number>((s,v)=>s+Math.round(v! * 100),0)/100;
      const sample = amounts.length && amounts.length <= 4 ? amounts.map(v=>money(v!)).join(" + ") : `Sum of ${amounts.length} signed ${metric === "revenue" ? "invoice lines" : metric === "labor_cost" ? "labor ledger lines" : "open documents"}`;
      equation = `${sample} = ${money(total)}${Math.round(total * 100) === Math.round(Number(value) * 100) ? "" : " · differs from the selected figure"}`;
    }
  }
  return <section className="metric-calculation"><h3>{names[metric]} calculation</h3><strong>{shown}</strong>
    {equation && <p className="metric-equation">{equation}</p>}
    {metric === "ar_aging" && <ArCalculation value={proof.value} refs={refs} records={records} onOpen={onOpen}/>}
    {(metric === "overtime_dollars" || metric === "overtime_hours") && <OvertimeInputs proof={proof} refs={refs}/>}
  </section>;
}
