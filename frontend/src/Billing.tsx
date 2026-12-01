import { useState } from "react";
import { ScreenScope, useScreenScope, searchResults } from "./useScreenScope";
import { CoverageCalculation } from "./FinancialExplanation";
import { api, chargesTotal, Coverage, isBillableCoverage } from "./api";
import { Badge, Card, Drawer, Icon, money, OpenRefs, PageHead, Person, SourcesLink, hhmm, shortDate } from "./ui";
import { InfoMark, MetricHelp } from "./MetricInfo";
import { Loadable, useLoad } from "./useLoad";

function NoteDrawer({ c, onClose, onOpen }: { c: Coverage; onClose: () => void; onOpen: OpenRefs }) {
  useScreenScope("billing_record", { building: c.building, date: c.date, shift: c.shift, posting_id: c.posting_id,
    invoice_ref: c.invoice_ref, billable: c.billable, invoiced_amount: c.invoiced_amount, status: c.status });
  const amount = (value: number | null) => value === null ? "Unavailable" : money(value);
  return (
    <Drawer onClose={onClose} head={<><div className="eyebrow">Backup note</div><h2>{c.posting_id} · {c.building}</h2></>}>
      <div className="stack">
        <div className="recon-pair"><section><small>Contract calculation</small><strong>{amount(c.billable)}</strong><span translate="no">{c.posting_id}</span></section>
          <section><small>Matched invoice line</small><strong>{c.invoice_ref ? amount(c.invoiced_amount) : "Unbilled"}</strong><span translate="no">{c.invoice_ref ?? "No matching line"}</span></section>
        </div>
        {c.invoice_ref && c.billable !== null && c.invoiced_amount !== null && <p className="recon-delta">Invoice less contract <b>{money(c.invoiced_amount-c.billable)}</b></p>}
        <Card title="How the amount is built" sub="Contract inputs for the service date. The final charge rounds to cents.">
          <CoverageCalculation row={c} onOpen={onOpen}/>
        </Card>
        {c.backup_note ? <section><h3>Client backup note</h3><pre className="note">{c.backup_note}</pre>
          <a className="btn ghost" target="_blank" rel="noreferrer" href={"/api/coverage/"+encodeURIComponent(c.posting_id)+"/note"}>Print / export note <Icon name="arrow" size={13}/></a></section> : <p className="muted">No note for this shift.</p>}
        <SourcesLink title={c.posting_id} label={c.invoice_ref ? "Dispatch posting and invoice line" : "Dispatch posting"}
          refs={[{ source: "dispatch_posting", ref: c.posting_id }, ...(c.invoice_ref ? [{ source: "invoice_line", ref: c.invoice_ref }] : [])]} onOpen={onOpen} />
      </div>
    </Drawer>
  );
}

export function Billing({ onOpen, initialSite = "" }: { onOpen: OpenRefs; initialSite?: string }) {
  const state = useLoad(api.coverage);
  const [filter, setFilter] = useState<"all" | "unbilled" | "billed" | "difference" | null>(null);
  const [site, setSite] = useState(initialSite);
  const [query,setQuery] = useState("");
  const [order,setOrder] = useState("amount");
  const [note, setNote] = useState<Coverage | null>(null);
  return (
    <Loadable state={state} what="coverage billing">
      {(all) => {
        const portfolio = all.filter(isBillableCoverage);
        const sites = [...new Set(portfolio.map(r => r.building))].sort();
        const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const rows = portfolio.filter(r => (!site || r.building === site) && words.every(word =>
          [r.posting_id,r.covering_name,r.building,r.date,r.invoice_ref].join(" ").toLowerCase().includes(word)));
        const unbilled = rows.filter((r) => !r.invoice_ref);
        const billed = rows.filter((r) => r.invoice_ref);
        const mismatched = billed.filter((r) => r.invoiced_amount !== null && r.billable !== null && Number(r.invoiced_amount) !== Number(r.billable));
        const total = rows.reduce((s, r) => s + Number(r.billable ?? 0), 0);
        const unbilledAmt = chargesTotal(unbilled);

        const unbilledLabel = unbilledAmt === null ? "Pending pricing" : money(unbilledAmt);
        const balances = [...new Set(rows.map(r => r.building))].map(name => {
          const shifts = rows.filter(r => r.building === name);
          const outstanding = shifts.filter(r => !r.invoice_ref);
          const fullyPriced = outstanding.every(r => r.billable !== null);
          const remaining = outstanding.reduce((sum, r) => sum + Number(r.billable), 0);
          const complete = shifts.every(r => r.billable !== null);
          const expected = shifts.reduce((sum, r) => sum + Number(r.billable ?? 0), 0);
          return { name, remaining, fullyPriced, count: outstanding.length, expected, complete };
        }).sort((a,b) => b.remaining - a.remaining || b.expected - a.expected);
        const largest = Math.max(1, ...balances.map(b => b.expected));
        const issued = billed.reduce((sum,r) => sum + Number(r.invoiced_amount ?? 0), 0);
        const missingAmounts = billed.filter(r => r.invoiced_amount === null).length;
        const only = filter ?? (unbilled.length ? "unbilled" : mismatched.length ? "difference" : "all");
        const groups = { all: rows, unbilled, billed, difference: mismatched };
        const labels = { all: "All shifts", unbilled: "Awaiting invoice", billed: "Invoiced", difference: "Amount differences" };
        const shown = [...groups[only]].sort((a,b) => order === "date" ? b.date.localeCompare(a.date) || a.posting_id.localeCompare(b.posting_id) : Number(b.billable) - Number(a.billable) || a.date.localeCompare(b.date));
        return (
          <div className="task-page billing-page">
            <ScreenScope section="billing" fields={{ building: site, filter: only, status: labels[only], sort: order,
              filtered_billable_shifts: rows.length,
              unbilled_shifts: unbilled.length, unbilled_dollars: unbilledAmt == null ? undefined : Number(unbilledAmt.toFixed(2)),
              ...searchResults(query, shown, "matching_posting_ids", r => r.posting_id) }}/>
            <PageHead title="Coverage billing" />
            <div className="ledger-toolbar"><input type="search" aria-label="Search coverage records" placeholder="Search posting, invoice or employee" value={query} onChange={e=>setQuery(e.target.value)}/>
              <select aria-label="Billing building" value={site} onChange={e=>setSite(e.target.value)}><option value="">All buildings</option>{site && !sites.includes(site) && <option value={site}>{site}</option>}{sites.map(name=><option key={name} value={name} translate="no">{name}</option>)}</select>
              {(query || site) && <button className="link small" onClick={()=>{setSite("");setQuery("");}}>Clear filters</button>}
            </div>
            <div className="report-spread">
              <section className="report-lead">
                <h2>Awaiting invoice</h2>
                <button className="lead-value" aria-haspopup="dialog" aria-label={`${unbilledLabel} awaiting invoice. View calculation and sources`} onClick={() => onOpen("Coverage awaiting invoice", unbilled.map(r => ({source:"dispatch_posting",ref:r.posting_id})), {kind:"coverage", amount:unbilledAmt ?? "", building:site || undefined, scope:query.trim() ? (site || "All buildings") + " · billing search " + query.trim() : undefined})}>{unbilledLabel} <InfoMark/></button>
                <p>{unbilled.length} of {rows.length} billable shifts have no matching invoice line.</p>
                <div className="balance-foot">
                  <div className="billing-measure metric-with-help"><button onClick={() => onOpen("Contract value of billable shifts", rows.map(r => ({source:"dispatch_posting",ref:r.posting_id})))}><small>Contract value</small><strong>{rows.some(r => r.billable === null) ? "Incomplete" : money(total)}</strong></button>
                    <MetricHelp label="Contract value" value={rows.some(r=>r.billable === null) ? "Incomplete" : money(total)} definition={`Add the contract-calculated billable amounts across ${rows.length} coverage postings in the selected building and search. If a charge is missing, the total is incomplete.`} refs={rows.map(r=>({source:"dispatch_posting",ref:r.posting_id}))} onOpen={onOpen}/></div>
                  <div className="billing-measure metric-with-help"><button onClick={() => onOpen("Matched invoice amounts", billed.map(r => ({source:"invoice_line",ref:r.invoice_ref!})))}><small>On matched invoices</small><strong>{missingAmounts ? "Incomplete" : money(issued)}</strong></button>
                    <MetricHelp label="On matched invoices" value={missingAmounts ? "Incomplete" : money(issued)} definition={`Add the invoice amounts recorded for the ${billed.length} matched coverage postings in this selection. If a linked invoice amount is missing, the total is incomplete.`} refs={billed.map(r=>({source:"invoice_line",ref:r.invoice_ref!}))} onOpen={onOpen}/></div>
                </div>
              </section>
              <section className="invoice-chart" aria-label="Contract value by building">
                <h2>Contract value by building</h2>
                <div className="invoice-legend"><span><i/>Matched to invoice</span><span><i/>Awaiting invoice</span></div>
                {balances.map(b => <button key={b.name} className="invoice-chart-row" aria-pressed={site === b.name}
                  aria-label={b.name + ", " + (b.fullyPriced ? money(b.remaining) : "Pending pricing") + " awaiting invoice. Filter coverage register"}
                  onClick={() => { setSite(b.name); setFilter(b.count ? "unbilled" : "all"); }}>
                  <strong translate="no">{b.name}</strong>
                  <span>{b.count ? (b.fullyPriced ? money(b.remaining) + " unbilled" : "Pending pricing") : b.complete ? "Fully matched" : "Contract amount unavailable"}</span>
                  {b.complete && b.expected >= b.remaining && b.remaining >= 0 && <i className="invoice-plot" aria-hidden="true">
                    <i style={{width: (b.expected - b.remaining) / largest * 100 + "%"}}/>
                    <i style={{width: b.remaining / largest * 100 + "%"}}/>
                  </i>}
                </button>)}
                {!balances.length && <p className="muted small">No billable shifts in this selection.</p>}
              </section>
            </div>
            <Card flush className="task-register" title="Coverage register" sub={`${shown.length} matching shifts`} actions={
              <select aria-label="Sort coverage" value={order} onChange={e=>setOrder(e.target.value)}><option value="amount">Highest amount</option><option value="date">Latest shift</option></select>
            }>
              <nav className="register-tabs" aria-label="Invoice status">
                {(["unbilled", "difference", "billed", "all"] as const).map(key => <button key={key} aria-pressed={only === key} onClick={() => setFilter(key)}>{labels[key]} <b>{groups[key].length}</b></button>)}
              </nav>
              <div className="table-wrap">
                <table className="t">
                  <thead><tr><th>Shift</th><th>Building</th><th>Covered by</th><th className="r">On site</th><th className="r">Billable</th><th>Invoice</th><th /></tr></thead>
                  <tbody>
                    {!shown.length && <tr><td colSpan={7} className="empty">No coverage shifts match this selection.</td></tr>}
                    {shown.map((r) => {
                      const diff = r.invoice_ref && r.invoiced_amount !== null && r.billable !== null && Number(r.invoiced_amount) !== Number(r.billable);
                      return (
                        <tr key={r.posting_id} className="clickable" onClick={() => setNote(r)}>
                          <td className="nowrap"><div className="strong">{shortDate(r.date)}</div><div className="xs muted">{r.shift === "D" ? "Day" : "Night"} · <span className="mono">{r.posting_id}</span></div></td>
                          <td className="small" translate="no">{r.building}</td>
                          <td><Person name={r.covering_name} sub={`${r.fill_type === "OT" ? "Overtime" : r.fill_type === "STANDARD" ? "Replacement" : "Fill type unknown"}${r.position ? ` for a ${r.position}` : ""}${r.reason === "VACATION" ? " · vacation" : ""}`} /></td>
                          <td className="r tnum small">{hhmm(r.on_site_in) || "?"} to {hhmm(r.on_site_out) || "?"}</td>
                          <td className="r tnum strong">{r.billable === null ? "Unavailable" : money(r.billable)}</td>
                          <td>{r.invoice_ref ? <><Badge tone={diff ? "warn" : "good"} icon={diff ? "alert" : "check"}>{r.invoice_ref}</Badge>{diff && <div className="xs warn">billed {money(r.invoiced_amount)}</div>}</> : <Badge tone="crit" icon="alert">unbilled</Badge>}</td>
                          <td className="r"><button className="link small" onClick={(e) => { e.stopPropagation(); setNote(r); }}><Icon name="doc" size={12} />note</button></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>
            {note && <NoteDrawer c={note} onClose={() => setNote(null)} onOpen={onOpen} />}
          </div>
        );
      }}
    </Loadable>
  );
}
