import { useState } from "react";
import { api, Coverage } from "./api";
import { Badge, Card, Drawer, Icon, money, money0, OpenRefs, PageHead, Person, SourcesLink, Tile, hhmm, shortDate } from "./ui";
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
        <SourcesLink title={c.posting_id} label="open the dispatch posting and invoice line"
          refs={[{ source: "dispatch_posting", ref: c.posting_id }, ...(c.invoice_ref ? [{ source: "invoice_line", ref: c.invoice_ref }] : [])]} onOpen={onOpen} />
      </div>
    </Drawer>
  );
}

export function Billing({ onOpen }: { onOpen: OpenRefs }) {
  const state = useLoad(api.coverage);
  const [only, setOnly] = useState<"all" | "unbilled" | "billed">("all");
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
        const byBuilding = new Map<string, { total: number; unbilled: number; n: number }>();
        rows.forEach((r) => {
          const b = byBuilding.get(r.building) ?? { total: 0, unbilled: 0, n: 0 };
          b.total += Number(r.billable ?? 0); b.n += 1;
          if (!r.invoice_ref) b.unbilled += Number(r.billable ?? 0);
          byBuilding.set(r.building, b);
        });
        const shown = rows.filter((r) => only === "all" || (only === "unbilled" ? !r.invoice_ref : !!r.invoice_ref));
        return (
          <div className="stack">
            <PageHead eyebrow="Cost-plus coverage" title="Coverage billing">
              Cost-plus clients pay for a covered shift only when an invoice line carries the backup note their agreement requires.
              {" "}{rows.length} covered shifts are billable; {unbilled.length} of them are on no invoice.
            </PageHead>
            <div className="tiles">
              <Tile label="Billable coverage" icon="billing" value={money0(total)} sub={`${rows.length} covered shifts`} onClick={() => onOpen("Billable coverage", rows.map((r) => ({ source: "dispatch_posting", ref: r.posting_id })))} />
              <Tile label="Invoiced" icon="check" value={money0(total - unbilledAmt)} sub={`${billed.length} shifts matched to an invoice line`} onClick={() => onOpen("Invoiced coverage", billed.map((r) => ({ source: "invoice_line", ref: r.invoice_ref! })))} />
              <Tile label="Never invoiced" icon="alert" value={money(unbilledAmt)} sub={`${unbilled.length} shifts to bill`} tone={unbilled.length ? "crit" : undefined} onClick={() => onOpen("Unbilled coverage", unbilled.map((r) => ({ source: "dispatch_posting", ref: r.posting_id })))} />
              <Tile label="Billed at a different amount" icon="doc" value={String(mismatched.length)} sub={mismatched.length ? "Invoice and agreement disagree" : "Every invoice matches the formula"} tone={mismatched.length ? "warn" : undefined} onClick={() => onOpen("Amount mismatches", mismatched.map((r) => ({ source: "invoice_line", ref: r.invoice_ref! })))} />
            </div>
            <Card title="By building">
              <div className="money-rows">
                {[...byBuilding.entries()].map(([b, v]) => (
                  <div key={b} className="money-row" style={{ gridTemplateColumns: "150px 1fr 160px" }}>
                    <div><div className="mr-name">{b}</div><div className="mr-sub">{v.n} shifts</div></div>
                    <div className="stackbar" style={{ height: 14 }}>
                      <span className="seg-margin" style={{ width: `${((v.total - v.unbilled) / v.total) * 100}%` }} title={`Invoiced ${money(v.total - v.unbilled)}`} />
                      {v.unbilled > 0 && <span style={{ width: `${(v.unbilled / v.total) * 100}%`, background: "var(--crit)" }} title={`Unbilled ${money(v.unbilled)}`} />}
                    </div>
                    <div className="mr-total">{money(v.total)}<small className={v.unbilled ? "crit" : ""}>{v.unbilled ? `${money(v.unbilled)} unbilled` : "fully invoiced"}</small></div>
                  </div>
                ))}
              </div>
              <div className="legend" style={{ marginTop: 12 }}><span><i className="seg-margin" />Invoiced</span><span><i style={{ background: "var(--crit)" }} />Not on any invoice</span></div>
            </Card>
            <Card flush title="Covered shifts" actions={
              <div className="seg" role="group" aria-label="Filter">
                {(["all", "unbilled", "billed"] as const).map((o) => <button key={o} className={only === o ? "on" : ""} onClick={() => setOnly(o)}>{o === "all" ? `All ${rows.length}` : o === "unbilled" ? `Unbilled ${unbilled.length}` : `Invoiced ${billed.length}`}</button>)}
              </div>}>
              <div className="table-wrap">
                <table className="t">
                  <thead><tr><th>Shift</th><th>Building</th><th>Covered by</th><th className="r">On site</th><th className="r">Billable</th><th>Invoice</th><th /></tr></thead>
                  <tbody>
                    {shown.map((r) => {
                      const diff = r.invoice_ref && r.invoiced_amount !== null && r.billable !== null && Number(r.invoiced_amount) !== Number(r.billable);
                      return (
                        <tr key={r.posting_id} className="clickable" onClick={() => setNote(r)}>
                          <td className="nowrap"><div className="strong">{shortDate(r.date)}</div><div className="xs muted">{r.shift === "D" ? "Day" : "Night"} · <span className="mono">{r.posting_id}</span></div></td>
                          <td className="small">{r.building}</td>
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
