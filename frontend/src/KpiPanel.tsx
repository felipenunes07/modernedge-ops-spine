import { api, ArBucket, Client, KpiFigures, KpiRow, money, pct, Ref, RunInfo } from "./api";
import { Overview } from "./Overview";
import { Loadable, useLoad } from "./useLoad";

type Col = { key: keyof KpiFigures; label: string; fmt: (v: string | number) => string; refKey?: keyof KpiFigures; hint: string };

const COLS: Col[] = [
  { key: "contracted_headcount", label: "Contracted", fmt: String, hint: "Day + night posts on the last day, as amended" },
  { key: "active_headcount", label: "Active", fmt: String, hint: "Permanent employees whose home building it is" },
  { key: "headcount_variance", label: "Variance", fmt: (v) => (Number(v) > 0 ? `+${v}` : String(v)), hint: "Active minus contracted" },
  { key: "callout_rate", label: "Call-out rate", fmt: pct, hint: "Call-out shifts / scheduled shifts" },
  { key: "fill_rate", label: "Fill rate", fmt: pct, hint: "Filled / all non-cancelled dispatch postings" },
  { key: "overtime_hours", label: "OT hours", fmt: (v) => Number(v).toFixed(0), hint: "8 h per coverage shift filled on overtime" },
  { key: "overtime_dollars", label: "OT $", fmt: money, hint: "OT hours x covering employee's base rate x 1.5" },
  { key: "revenue", label: "Revenue", fmt: money, hint: "Invoice lines with service period in the month, both entities" },
  { key: "labor_cost", label: "Labor cost", fmt: money, hint: "GL labor for the building's department, both entities" },
  { key: "gross_margin", label: "Gross margin", fmt: money, hint: "Revenue minus labor cost" },
  { key: "gross_margin_pct", label: "GM %", fmt: pct, refKey: "gross_margin", hint: "Gross margin / revenue" },
  { key: "unbilled_coverage_count", label: "Unbilled #", fmt: String, hint: "Filled coverage at cost-plus buildings with no invoice line" },
  { key: "unbilled_coverage_dollars", label: "Unbilled $", fmt: money, hint: "Billable amount of those shifts" },
];

export function KpiPanel({ run, onOpen }: { run: RunInfo | null; onOpen: (title: string, refs: Ref[]) => void }) {
  const state = useLoad(api.kpis);
  return (
    <Loadable state={state} what="the KPIs">
      {(d) => <KpiBody rows={d.buildings} ar={d.ar_aging} clients={d.clients} run={run} onOpen={onOpen} />}
    </Loadable>
  );
}

function KpiBody({ rows, ar, clients, run, onOpen }: { rows: KpiRow[]; ar: ArBucket[]; clients: Client[]; run: RunInfo | null; onOpen: (title: string, refs: Ref[]) => void }) {
  const arTotal = ar.reduce((s, b) => s + b.open_amount, 0);

  return (
    <div className="stack">
      <Overview rows={rows} ar={ar} run={run} onOpen={onOpen} />
      <section className="card">
        <div className="card-head">
          <h2>KPIs by building</h2>
          <span className="muted">Click any figure to see the records it was computed from.</span>
        </div>
        <div className="scroll-x">
          <table className="grid">
            <thead>
              <tr>
                <th>Building</th>
                {COLS.map((c) => <th key={c.key} title={c.hint} className="num">{c.label}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.building}>
                  <th>
                    <div>{r.building}</div>
                    <div className="muted small">{r.client} · {r.pricing === "COST_PLUS" ? "cost plus" : "fixed fee"}</div>
                  </th>
                  {COLS.map((c) => {
                    const refs = r.refs[c.refKey ?? c.key] ?? [];
                    const v = r.figures[c.key];
                    const warn = (c.key === "headcount_variance" && Number(v) < 0) || (c.key === "unbilled_coverage_count" && Number(v) > 0);
                    return (
                      <td key={c.key} className="num">
                        <button className={`figure ${warn ? "warn" : ""}`} onClick={() => onOpen(`${r.building}: ${c.label} ${c.fmt(v)}`, refs)}>
                          {c.fmt(v)}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="two">
        <section className="card">
          <div className="card-head"><h2>AR aging</h2><span className="muted">Open as of the period end, both entities</span></div>
          <table className="grid">
            <tbody>
              {ar.map((b) => (
                <tr key={b.bucket}>
                  <th>{b.bucket === "current" ? "Current" : b.bucket === "over_90" ? "Over 90 days" : `${b.bucket.replace("_", " to ")} days`}</th>
                  <td className="num"><button className="figure" onClick={() => onOpen(`AR ${b.bucket}: ${money(b.open_amount)}`, b.refs ?? [])}>{money(b.open_amount)}</button></td>
                  <td className="bar-cell"><div className="bar" style={{ width: `${arTotal ? Math.max(0, (b.open_amount / arTotal) * 100) : 0}%` }} /></td>
                </tr>
              ))}
              <tr className="total"><th>Total open</th><td className="num"><button className="figure" onClick={() => onOpen(`AR total open: ${money(arTotal)}`, ar.flatMap((b) => b.refs ?? []))}>{money(arTotal)}</button></td><td /></tr>
            </tbody>
          </table>
        </section>

        <section className="card">
          <div className="card-head"><h2>Tie-outs</h2><span className="muted">Do the building figures add back to finance?</span></div>
          <table className="grid">
            <tbody>
              {run?.ties.map((t, i) => (
                <tr key={i}>
                  <th>
                    <div>{t.check}</div>
                    <div className="muted small">{t.scope}</div>
                  </th>
                  <td className="num small">{t.left_label}<br />{money(t.left)}</td>
                  <td className="num small">{t.right_label}<br />{money(t.right)}</td>
                  <td><button className="link" onClick={() => onOpen(`${t.check}, ${t.scope}`, t.refs ?? [])}>sources</button></td>
                  <td className={t.ok ? "good" : t.exact ? "bad" : "warn-text"}>{t.exact ? (t.ok ? "ties exactly" : `off by ${money(t.diff)}`) : `${Number(t.right) ? ((Number(t.diff) / Number(t.right)) * 100).toFixed(1) : "?"}% vs estimate${t.ok ? "" : ", investigate"}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      <section className="card">
        <div className="card-head"><h2>Clients</h2><span className="muted">Agreement, contracting legal entity and the ERP customer records it is invoiced as</span></div>
        <table className="grid">
          <thead><tr><th>Client</th><th>Contracting entity</th><th>Buildings</th><th>Invoiced as</th></tr></thead>
          <tbody>{clients.map((c) => (
            <tr key={c.name}>
              <th>{c.name}</th>
              <td>{c.contractor} <span className="muted small">{c.entity_code ?? "not an ERP entity"}</span></td>
              <td>{c.buildings.join(", ")}</td>
              <td><code>{c.erp_customers.join(", ")}</code></td>
            </tr>
          ))}</tbody>
        </table>
      </section>
    </div>
  );
}
