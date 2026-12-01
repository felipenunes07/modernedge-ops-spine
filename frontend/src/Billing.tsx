import { useEffect, useState } from "react";
import { api, Coverage, hhmm, money, Ref } from "./api";

export function Billing({ onOpen }: { onOpen: (title: string, refs: Ref[]) => void }) {
  const [rows, setRows] = useState<Coverage[]>([]);
  const [note, setNote] = useState<Coverage | null>(null);
  useEffect(() => { api.coverage().then((c) => setRows(c.filter((x) => x.billable !== null || x.invoice_ref))); }, []);
  const unbilled = rows.filter((r) => r.billable !== null && !r.invoice_ref);

  return (
    <div className="stack">
      <section className="card">
        <div className="card-head">
          <h2>Billable coverage ({rows.length})</h2>
          <span className="muted">Filled coverage at cost-plus buildings. {unbilled.length} not on any invoice: {money(unbilled.reduce((s, r) => s + (r.billable ?? 0), 0))}</span>
        </div>
        <div className="scroll-x">
          <table className="grid">
            <thead><tr><th>Posting</th><th>Building</th><th>Date</th><th>Covered by</th><th>Type</th><th>On site</th><th className="num">Billable</th><th>Invoice</th><th /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.posting_id}>
                <td><code>{r.posting_id}</code></td>
                <td className="small">{r.building}</td>
                <td className="num">{r.date} {r.shift === "D" ? "day" : "night"}</td>
                <td>{r.covering_name}<div className="muted small">{r.position ? `${r.position} post` : ""}</div></td>
                <td className="small">{r.fill_type === "OT" ? "overtime" : "replacement"}{r.reason === "VACATION" ? ", vacation" : ""}</td>
                <td className="num small">{hhmm(r.on_site_in) || "?"} to {hhmm(r.on_site_out) || "?"}</td>
                <td className="num">{r.billable !== null ? money(r.billable) : ""}</td>
                <td className="small">{r.invoice_ref
                  ? <>{r.invoice_ref}{r.invoiced_amount !== null && r.billable !== null && r.invoiced_amount !== r.billable ? <span className="warn-text"> billed {money(r.invoiced_amount)}</span> : null}</>
                  : <span className="status s-absent">unbilled</span>}</td>
                <td className="small">
                  {r.backup_note && <button className="link" onClick={() => setNote(r)}>note</button>}{" "}
                  <button className="link" onClick={() => onOpen(r.posting_id, [{ source: "dispatch_posting", ref: r.posting_id }, ...(r.invoice_ref ? [{ source: "invoice_line", ref: r.invoice_ref }] : [])])}>sources</button>
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </section>
      {note && (
        <section className="card">
          <div className="card-head"><h2>Backup note {note.posting_id}</h2><button className="ghost" onClick={() => setNote(null)}>Close</button></div>
          <pre className="json">{note.backup_note}</pre>
          <p className="muted small">Billable amount: 8 h x base rate {note.base_rate} {note.fill_type === "OT" ? "x 1.5 " : ""}x (1 + burden {note.burden}) x (1 + markup), rounded to the cent.</p>
        </section>
      )}
    </div>
  );
}
