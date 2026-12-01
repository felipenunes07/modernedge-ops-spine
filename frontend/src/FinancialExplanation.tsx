import type { ReactNode } from "react";
import type { EvidenceStatus } from "./MetricGuide";
import { api, type Coverage, type FinancialProof, type Ref } from "./api";
import { money, pct, shortDate, type OpenRefs } from "./ui";
import { Loadable, useLoad } from "./useLoad";
import "./financial-evidence.css";

const number = (v: unknown) => v == null || v === "" || !Number.isFinite(Number(v)) ? null : Number(v);
const decimal = (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 9 });
const rateMoney = (v: number) => v.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 8 });

export function OvertimeWages({ row }: { row: Coverage }) {
  const amount=number(row.overtime_dollars), rate=number(row.base_rate);
  const hours=number(row.calculation?.hours), multiplier=number(row.calculation?.multiplier);
  return <div className="posting-wages"><div className="k">Overtime wages</div><div className="v">{amount===null ? "Unavailable" : money(amount)}</div>
    {hours!==null && rate!==null && multiplier!==null && <small>{decimal(hours)} h × {rateMoney(rate)}/h × {decimal(multiplier)}</small>}</div>;
}

export function CoverageCalculation({ row, onOpen }: { row: Coverage; onOpen: OpenRefs }) {
  const calc = row.calculation;
  const hours = number(calc?.hours), rate = number(row.base_rate), multiplier = number(calc?.multiplier);
  const burden = number(row.burden), markup = number(calc?.markup), computed = number(calc?.computed), stored = number(row.billable);
  const inputs = [["Billable hours", hours === null ? null : decimal(hours) + " h"],
    ["Base rate", rate === null ? null : rateMoney(rate) + "/h"],
    ["Pay multiplier", multiplier === null ? null : "×" + decimal(multiplier) + (row.fill_type === "OT" ? " overtime" : "")],
    ["Labor burden", burden === null ? null : decimal(burden * 100) + "%"],
    ["Effective markup", markup === null ? null : decimal(markup * 100) + "%"]];
  return <div className="financial-calculation">
    <dl className="financial-inputs">{inputs.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? "Unavailable"}</dd></div>)}</dl>
    {hours !== null && rate !== null && multiplier !== null && burden !== null && markup !== null && computed !== null ?
      <p className="financial-equation">{decimal(hours)} h × {rateMoney(rate)}/h × {decimal(multiplier)} × {decimal(1 + burden)} × {decimal(1 + markup)} = <strong>{money(computed)}</strong></p>
      : <p className="small muted">The stored inputs are incomplete for this calculation.</p>}
    {computed !== null && stored !== null && computed !== stored && <p className="warn small">Stored billable amount {money(stored)} differs from the contract calculation by {money(stored - computed)}.</p>}
    {row.building && <button className="link small" onClick={() => onOpen(row.building + " · terms on " + row.date,
      [{ source:"contract", ref:row.building }, ...(calc?.document ? [{ source:"contract_document", ref:calc.document }] : [])])}>Service-date contract terms</button>}
  </div>;
}

type Methodology = (status?: EvidenceStatus, missingAmount?: boolean) => ReactNode;

function UnbilledProof({ amount, refs, onOpen, methodology }: { amount: string | number; refs: Ref[]; onOpen: OpenRefs; methodology: Methodology }) {
  const state = useLoad(api.coverage);
  const ids = refs.filter(ref => ref.source === "dispatch_posting").map(ref => ref.ref);
  const expected = number(amount);
  const byId = new Map((state.data ?? []).map(row => [row.posting_id,row]));
  const postings = ids.flatMap(id => byId.has(id) ? [byId.get(id)!] : []);
  const incomplete = postings.length < ids.length || postings.some(row => number(row.billable) === null || row.status !== "FILLED" || Boolean(row.invoice_ref));
  const actualCents = postings.reduce((cents,row)=>cents+Math.round((number(row.billable) ?? 0)*100),0);
  const actual = actualCents / 100;
  const matches = expected !== null && Math.round(expected * 100) === actualCents;
  let status: EvidenceStatus | undefined;
  if (state.loading) status={label:"Checking evidence",detail:"Loading the billable values for the selected postings."};
  else if (state.error) status={label:"Evidence unavailable",detail:"Contributing coverage postings could not be retrieved."};
  else if (incomplete || expected===null) status={label:"Incomplete pricing",detail:"A complete amount is unavailable because a posting or billable amount is missing or has changed."};
  else if (!matches) status={label:"Reconciliation difference",detail:"The selected amount differs from the sum of stored coverage charges."};
  else if (postings.some(row=>number(row.calculation?.computed)===null)) status={label:"Stored posting amounts",detail:"The saved charges are available. Some contract inputs needed to reproduce them are missing."};
  else if (postings.some(row=>Math.round(number(row.calculation?.computed)!*100)!==Math.round(number(row.billable)!*100))) status={label:"Contract calculation difference",detail:"At least one stored shift charge differs from its service-date contract calculation."};
  return <><section className="financial-proof"><h3>Unbilled coverage calculation</h3>
    <Loadable state={state} what="contributing coverage shifts">{() => {
      return <>
        <p className="financial-lead"><strong>{expected === null || incomplete ? "Unavailable" : money(expected)}</strong><span>{ids.length} covered {ids.length === 1 ? "shift" : "shifts"} without a matched invoice line</span></p>
        {incomplete ? <p className="warn small">Some linked shifts or billable values are unavailable or have changed. A complete reconciliation is unavailable.</p> :
          expected !== null && <p className={matches ? "financial-equation" : "warn small"}>
            {postings.length > 0 && postings.length <= 8 ? postings.map(row => money(row.billable)).join(" + ") : "Sum of stored shift charges"} = <strong>{money(actual)}</strong>
            {!matches && " · difference from the selected figure " + money(actual - expected)}
          </p>}
        {postings.map(row => <article key={row.posting_id} className="financial-posting">
          <header><div><button className="link" onClick={() => onOpen(row.posting_id, [{ source:"dispatch_posting", ref:row.posting_id }])}>{row.posting_id}</button>
            <small>{shortDate(row.date)} · {row.shift === "D" || row.shift === "DAY" ? "Day" : row.shift === "N" || row.shift === "NIGHT" ? "Night" : row.shift} · {row.building}</small></div>
            <strong>{row.billable === null ? "Unavailable" : money(row.billable)}</strong></header>
          <p className="small muted">{row.covering_name ?? "Unidentified worker"} · {row.invoice_ref || "No matched invoice"}</p>
          <CoverageCalculation row={row} onOpen={onOpen}/>
        </article>)}
      </>;
    }}</Loadable>
  </section>{methodology(status, !state.loading && !state.error && (incomplete || expected===null))}</>;
}

export function FinancialExplanation({ proof, refs, onOpen, methodology }: { proof: FinancialProof; refs: Ref[]; onOpen: OpenRefs; methodology: Methodology }) {
  if (proof.kind === "coverage") return <UnbilledProof amount={proof.amount} refs={refs} onOpen={onOpen} methodology={methodology}/>;
  const revenue = number(proof.revenue), labor = number(proof.labor);
  const margin = revenue !== null && labor !== null ? (Math.round(revenue * 100) - Math.round(labor * 100)) / 100 : null;
  return <section className="financial-proof"><h3>Gross margin calculation</h3>
    <dl className="financial-margin">
      <div><dt>Service-month revenue</dt><dd>{revenue === null ? "Unavailable" : money(revenue)}</dd></div>
      <div><dt>{proof.pooled && labor !== null ? "Portfolio GL labor" : "Labor cost"}</dt><dd>{labor === null ? "Pending allocation" : money(labor)}</dd></div>
      <div><dt>Gross margin dollars</dt><dd>{margin === null ? "Pending" : money(margin)}</dd></div>
      <div><dt>Gross margin percentage</dt><dd>{margin === null || revenue === null ? "Pending" : revenue === 0 ? "No revenue" : pct(margin / revenue)}</dd></div>
    </dl>
    {revenue !== null && labor !== null && margin !== null && <>
      <p className="financial-equation">{money(revenue)} revenue − {money(labor)} labor = <strong>{money(margin)}</strong></p>
      {revenue !== 0 ? <p className="financial-equation">{money(margin)} ÷ {money(revenue)} × 100 = <strong>{pct(margin / revenue)}</strong></p>
        : <p className="small muted">Zero service-month revenue leaves the percentage undefined.</p>}
    </>}
    {labor === null && <p className="small muted">A shared ledger department still needs an allocation. Its labor and margin cannot yet be assigned to this scope.</p>}
    {proof.pooled && labor !== null && <p className="small muted">The portfolio uses the general-ledger total, including departments shared across buildings.</p>}
  </section>;
}
