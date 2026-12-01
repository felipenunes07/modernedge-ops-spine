import { useState } from "react";
import { api, Coverage } from "./api";
import { Badge, Card, Drawer, Icon, money, OpenRefs, PageHead, Person, SourcesLink, hhmm, shortDate } from "./ui";
import { Loadable, useLoad } from "./useLoad";

function NoteDrawer({ c, onClose, onOpen }: { c: Coverage; onClose: () => void; onOpen: OpenRefs }) {
  const ot = c.fill_type === "OT";
  const base = Number(c.base_rate ?? 0), burden = Number(c.burden ?? 0);
  const wages = 8 * base * (ot ? 1.5 : 1);
  const loaded = wages * (1 + burden);
  const markup = loaded ? Number(c.billable ?? 0) / loaded - 1 : 0;
  return (
    <Drawer onClose={onClose} head={<><div className="eyebrow">Backup note</div><h2>{c.posting_id} · {c.building}</h2></>}>
      <div className="stack">
        <div className="money-box">
          <div><div className="k">Billable amount</div><div className="v">{money(c.billable)}</div></div>
          <div><div className="k">On invoice</div><div className="v" style={{ fontSize: 15 }}>{c.invoice_ref ?? <span className="crit">not invoiced</span>}</div></div>
        </div>
        <Card title="How the amount is built" sub="8 h x base rate x OT multiplier x (1 + burden) x (1 + markup), rounded to the cent">
          <table className="t">
            <tbody>
              <tr><td>Base rate of {c.covering_name}</td><td className="r">{money(base)} / h</td></tr>
              <tr><td>8 hours{ot ? " on overtime (x 1.5)" : ""}</td><td className="r">{money(wages)}</td></tr>
              <tr><td>Labor burden {(burden * 100).toFixed(0)}%</td><td className="r">{money(loaded)}</td></tr>
              <tr><td>Cost-plus markup {(markup * 100).toFixed(0)}%</td><td className="r strong">{money(c.billable)}</td></tr>
            </tbody>
          </table>
        </Card>
        {c.backup_note ? <pre className="note">{c.backup_note}</pre> : <p className="muted">No note for this shift.</p>}
        <SourcesLink title={c.posting_id} label={c.invoice_ref ? "Dispatch posting and invoice line" : "Dispatch posting"}
          refs={[{ source: "dispatch_posting", ref: c.posting_id }, ...(c.invoice_ref ? [{ source: "invoice_line", ref: c.invoice_ref }] : [])]} onOpen={onOpen} />
      </div>
    </Drawer>
  );
}

export function Billing({ onOpen }: { onOpen: OpenRefs }) {
  const state = useLoad(api.coverage);
  const [filter, setFilter] = useState<"all" | "unbilled" | "billed" | "difference" | null>(null);
  const [site, setSite] = useState("");
  const [note, setNote] = useState<Coverage | null>(null);
  return (
    <Loadable state={state} what="coverage billing">
      {(all) => {
        const rows = all.filter((x) => x.billable !== null || x.invoice_ref);
        const unbilled = rows.filter((r) => r.billable !== null && !r.invoice_ref);
        const billed = rows.filter((r) => r.invoice_ref);
        const mismatched = billed.filter((r) => r.invoiced_amount !== null && r.billable !== null && Number(r.invoiced_amount) !== Number(r.billable));
        const total = rows.reduce((s, r) => s + Number(r.billable ?? 0), 0);
        const unbilledAmt = unbilled.reduce((s, r) => s + Number(r.billable ?? 0), 0);
        const sites = [...new Set(rows.map(r => r.building))].sort();
        const balances = sites.map(name => {
          const pending = unbilled.filter(r => r.building === name);
          return { name, count: pending.length, amount: pending.reduce((sum, r) => sum + Number(r.billable), 0) };
        }).sort((a,b) => b.amount - a.amount);
        const ranked = balances.filter(b => b.count);
        const issued = billed.reduce((sum,r) => sum + Number(r.invoiced_amount ?? 0), 0);
        const missingAmounts = billed.filter(r => r.invoiced_amount === null).length;
        const only = filter ?? (unbilled.length ? "unbilled" : mismatched.length ? "difference" : "all");
        const groups = { all: rows, unbilled, billed, difference: mismatched };
        const labels = { all: "All shifts", unbilled: "Awaiting invoice", billed: "Invoiced", difference: "Amount differences" };
        const atSite = (r: Coverage) => !site || r.building === site;
        const shown = groups[only].filter(atSite).sort((a,b) => Number(b.billable) - Number(a.billable) || a.date.localeCompare(b.date));
        return (
          <div className="task-page billing-page">
            <PageHead title="Coverage billing" />
            <div className="report-spread">
              <section className="report-lead">
                <h2>Awaiting invoice</h2>
                <button className="lead-value" onClick={() => onOpen("Coverage awaiting invoice", unbilled.map(r => ({source:"dispatch_posting",ref:r.posting_id})))}>{money(unbilledAmt)} <Icon name="link" size={15}/></button>
                <p>{unbilled.length} of {rows.length} billable shifts have no matching invoice line.</p>
                <div className="balance-foot">
                  <button onClick={() => onOpen("Contract value of billable shifts", rows.map(r => ({source:"dispatch_posting",ref:r.posting_id})))}><small>Contract value</small><strong>{money(total)}</strong></button>
                  <button onClick={() => onOpen("Matched invoice amounts", billed.map(r => ({source:"invoice_line",ref:r.invoice_ref!})))}><small>On matched invoices</small><strong>{missingAmounts ? "Incomplete" : money(issued)}</strong></button>
                </div>
              </section>
              <section className="balance-sites"><h2>Outstanding balances</h2>
                {ranked.map(b => <button key={b.name} aria-pressed={site === b.name && only === "unbilled"} onClick={() => {setSite(b.name); setFilter("unbilled");}}>
                  <div><strong translate="no">{b.name}</strong><span>{b.count} {b.count === 1 ? "shift" : "shifts"}</span></div><b>{money(b.amount)}</b>
                  <i aria-hidden="true"><i style={{width: `${ranked[0].amount ? b.amount / ranked[0].amount * 100 : 0}%`}}/></i>
                </button>)}
                {!ranked.length && <p>All billable shifts have a matching invoice.</p>}
              </section>
            </div>
            <Card flush className="task-register" title="Coverage register" sub={`${shown.length} matching shifts · largest billable amount first`} actions={
              <select aria-label="Billing building" value={site} onChange={e => setSite(e.target.value)}><option value="">All buildings</option>{sites.map(name => <option key={name} value={name} translate="no">{name}</option>)}</select>
            }>
              <nav className="register-tabs" aria-label="Invoice status">
                {(["unbilled", "difference", "billed", "all"] as const).map(key => <button key={key} aria-pressed={only === key} onClick={() => setFilter(key)}>{labels[key]} <b>{groups[key].filter(atSite).length}</b></button>)}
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
                          <td><Person name={r.covering_name} sub={`${r.fill_type === "OT" ? "Overtime" : "Replacement"}${r.position ? ` for a ${r.position}` : ""}${r.reason === "VACATION" ? " · vacation" : ""}`} /></td>
                          <td className="r tnum small">{hhmm(r.on_site_in) || "?"} to {hhmm(r.on_site_out) || "?"}</td>
                          <td className="r tnum strong">{money(r.billable)}</td>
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
