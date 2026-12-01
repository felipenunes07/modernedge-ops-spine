import { useState } from "react";
import { ArBucket, KpiRow, money, pct, Ref, RunInfo } from "./api";

type Alert = { level: "critical" | "warning" | "info"; text: string; refs: Ref[] };
const ICON = { critical: "▲", warning: "●", info: "■" };
const LABEL = { critical: "Act", warning: "Check", info: "Note" };

function Tile({ label, value, sub, refs, onOpen }: { label: string; value: string; sub: string; refs: Ref[]; onOpen: (t: string, r: Ref[]) => void }) {
  return (
    <button className="tile" onClick={() => onOpen(`${label}: ${value}`, refs)}>
      <span className="tile-label">{label}</span>
      <span className="tile-value">{value}</span>
      <span className="tile-sub">{sub}</span>
    </button>
  );
}

/** Horizontal bars, one series, one axis: thin marks, value at the data end, hover tooltip. */
function Bars({ title, rows, fmt, max, onOpen }: {
  title: string; rows: { label: string; value: number; refs: Ref[]; note: string }[]; fmt: (v: number) => string; max: number;
  onOpen: (t: string, r: Ref[]) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const top = Math.max(max, ...rows.map((r) => r.value)) || 1;
  return (
    <figure className="bars" aria-label={title}>
      <figcaption>{title}</figcaption>
      {rows.map((r, i) => (
        <button key={r.label} className="bar-row" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}
          onFocus={() => setHover(i)} onBlur={() => setHover(null)} onClick={() => onOpen(`${r.label}: ${title} ${fmt(r.value)}`, r.refs)}>
          <span className="bar-label">{r.label}</span>
          <span className="bar-track">
            <span className="bar-fill" style={{ width: `${Math.max(0, (r.value / top) * 100)}%` }} />
            {hover === i && <span className="bar-tip" role="tooltip">{r.label}: {fmt(r.value)}<br /><span className="muted">{r.note}</span></span>}
          </span>
          <span className="bar-value">{fmt(r.value)}</span>
        </button>
      ))}
      <table className="sr-only"><tbody>{rows.map((r) => <tr key={r.label}><th>{r.label}</th><td>{fmt(r.value)}</td></tr>)}</tbody></table>
    </figure>
  );
}

export function Overview({ rows, ar, run, onOpen }: { rows: KpiRow[]; ar: ArBucket[]; run: RunInfo | null; onOpen: (t: string, r: Ref[]) => void }) {
  const n = (v: string | number) => Number(v);
  const refs = (k: keyof KpiRow["refs"]) => rows.flatMap((r) => r.refs[k] ?? []);
  const revenue = rows.reduce((s, r) => s + n(r.figures.revenue), 0);
  const margin = rows.reduce((s, r) => s + n(r.figures.gross_margin), 0);
  const callouts = rows.reduce((s, r) => s + r.figures.callout_shifts, 0);
  const scheduled = rows.reduce((s, r) => s + r.figures.scheduled_shifts, 0);
  const postings = rows.reduce((s, r) => s + (r.refs.fill_rate?.length ?? 0), 0);
  const filled = rows.reduce((s, r) => s + n(r.figures.fill_rate) * (r.refs.fill_rate?.length ?? 0), 0);
  const unbilled = rows.reduce((s, r) => s + n(r.figures.unbilled_coverage_dollars), 0);
  const unbilledN = rows.reduce((s, r) => s + r.figures.unbilled_coverage_count, 0);
  const late = ar.filter((b) => b.bucket !== "current" && b.bucket !== "1_30");
  const lateAmt = late.reduce((s, b) => s + b.open_amount, 0);

  const alerts: Alert[] = [];
  for (const r of rows) {
    const f = r.figures;
    if (f.headcount_variance < 0) alerts.push({ level: "critical", text: `${r.building}: ${f.active_headcount} active against ${f.contracted_headcount} contracted posts`, refs: r.refs.headcount_variance ?? [] });
    if (f.unbilled_coverage_count > 0) alerts.push({ level: "critical", text: `${r.building}: ${f.unbilled_coverage_count} coverage shift(s) never invoiced, ${money(f.unbilled_coverage_dollars)}`, refs: r.refs.unbilled_coverage_count ?? [] });
    if (n(f.fill_rate) < 0.8) alerts.push({ level: "warning", text: `${r.building}: only ${pct(f.fill_rate)} of open shifts were filled`, refs: r.refs.fill_rate ?? [] });
    if (n(f.gross_margin_pct) < 0.05) alerts.push({ level: "warning", text: `${r.building}: gross margin ${pct(f.gross_margin_pct)}`, refs: r.refs.gross_margin ?? [] });
  }
  for (const t of run?.ties ?? []) if (!t.ok) alerts.push({ level: t.exact ? "critical" : "warning", text: `${t.check}, ${t.scope}: ${t.left_label} differs from ${t.right_label} by ${money(t.diff)}`, refs: t.refs ?? [] });
  if (run && run.summary.held > 0) alerts.push({ level: "info", text: `${run.summary.held} absence(s) held for review, not written to payroll`, refs: [] });
  const over90 = ar.find((b) => b.bucket === "over_90");
  if (over90 && over90.open_amount > 0) alerts.push({ level: "warning", text: `${money(over90.open_amount)} receivable more than 90 days past due`, refs: over90.refs ?? [] });
  const order = { critical: 0, warning: 1, info: 2 };
  alerts.sort((a, b) => order[a.level] - order[b.level]);

  return (
    <div className="stack">
      <div className="tiles">
        <Tile label="Revenue" value={money(revenue)} sub={`${rows.length} buildings, service month`} refs={refs("revenue")} onOpen={onOpen} />
        <Tile label="Gross margin" value={pct(revenue ? margin / revenue : 0)} sub={money(margin)} refs={refs("gross_margin")} onOpen={onOpen} />
        <Tile label="Call-out rate" value={pct(scheduled ? callouts / scheduled : 0)} sub={`${callouts} of ${scheduled} scheduled shifts`} refs={refs("callout_shifts")} onOpen={onOpen} />
        <Tile label="Fill rate" value={pct(postings ? filled / postings : 0)} sub={`${Math.round(filled)} of ${postings} open shifts`} refs={refs("fill_rate")} onOpen={onOpen} />
        <Tile label="Unbilled coverage" value={money(unbilled)} sub={`${unbilledN} shift(s) at cost-plus buildings`} refs={refs("unbilled_coverage_count")} onOpen={onOpen} />
        <Tile label="AR over 30 days" value={money(lateAmt)} sub="both legal entities" refs={late.flatMap((b) => b.refs ?? [])} onOpen={onOpen} />
      </div>

      <div className="two">
        <section className="card">
          <div className="card-head"><h2>Needs attention ({alerts.length})</h2></div>
          <ul className="alerts">
            {alerts.map((a, i) => (
              <li key={i} className={`alert a-${a.level}`}>
                <span className="alert-badge"><span aria-hidden>{ICON[a.level]}</span> {LABEL[a.level]}</span>
                <span>{a.text}</span>
                {a.refs.length > 0 && <button className="link" onClick={() => onOpen(a.text, a.refs)}>sources</button>}
              </li>
            ))}
            {alerts.length === 0 && <li className="muted">Nothing needs attention.</li>}
          </ul>
        </section>
        <section className="card charts">
          <Bars title="Gross margin %" max={0} fmt={(v) => pct(v)} onOpen={onOpen}
            rows={[...rows].sort((a, b) => n(b.figures.gross_margin_pct) - n(a.figures.gross_margin_pct)).map((r) => ({
              label: r.building, value: n(r.figures.gross_margin_pct), refs: r.refs.gross_margin ?? [],
              note: `${money(r.figures.revenue)} revenue, ${money(r.figures.labor_cost)} labor`,
            }))} />
          <Bars title="Call-out rate" max={0} fmt={(v) => pct(v)} onOpen={onOpen}
            rows={[...rows].sort((a, b) => n(b.figures.callout_rate) - n(a.figures.callout_rate)).map((r) => ({
              label: r.building, value: n(r.figures.callout_rate), refs: r.refs.callout_shifts ?? [],
              note: `${r.figures.callout_shifts} call-outs over ${r.figures.scheduled_shifts} scheduled shifts`,
            }))} />
        </section>
      </div>
    </div>
  );
}
