import { KpiFigures, KpiRow } from "./api";
import { Card, money, OpenRefs, pct } from "./ui";

type Col = { key: keyof KpiFigures; label: string; fmt: (v: string | number) => string; flag?: (r: KpiFigures) => boolean };

const COLS: Col[] = [
  { key: "contracted_headcount", label: "Contracted", fmt: String },
  { key: "active_headcount", label: "Active", fmt: String },
  { key: "headcount_variance", label: "Variance", fmt: (v) => (Number(v) > 0 ? `+${v}` : String(v)), flag: (r) => r.headcount_variance < 0 },
  { key: "scheduled_shifts", label: "Scheduled", fmt: String },
  { key: "callout_shifts", label: "Call-outs", fmt: String },
  { key: "callout_rate", label: "Call-out rate", fmt: (v) => pct(v) },
  { key: "fill_rate", label: "Fill rate", fmt: (v) => pct(v), flag: (r) => Number(r.fill_rate) < 0.8 },
  { key: "overtime_hours", label: "OT hours", fmt: (v) => Number(v).toFixed(0) },
  { key: "overtime_dollars", label: "OT $", fmt: money },
  { key: "revenue", label: "Revenue", fmt: money },
  { key: "labor_cost", label: "Labor cost", fmt: money },
  { key: "gross_margin", label: "Gross margin", fmt: money },
  { key: "gross_margin_pct", label: "GM %", fmt: (v) => pct(v), flag: (r) => r.gross_margin_pct !== "" && Number(r.gross_margin_pct) < 0.05 },
  { key: "unbilled_coverage_count", label: "Unbilled #", fmt: String, flag: (r) => r.unbilled_coverage_count > 0 },
  { key: "unbilled_coverage_dollars", label: "Unbilled $", fmt: money, flag: (r) => r.unbilled_coverage_count > 0 },
];

/** The same figures as output/kpis_by_building.csv, column for column; every cell opens its records. */
export function KpiTable({ rows, onOpen }: { rows: KpiRow[]; onOpen: OpenRefs }) {
  return (
    <Card flush className="kpi-table" title="KPIs by building" sub="Select a value to inspect its contributing records.">
      <div className="table-wrap">
        <table className="t">
          <thead><tr><th>Building</th>{COLS.map((c) => <th key={c.key} className="r">{c.label}</th>)}</tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.building}>
                <td className="nowrap"><div className="strong">{r.building}</div><div className="xs muted">{r.pricing === "COST_PLUS" ? "Cost plus" : "Fixed fee"}</div></td>
                {COLS.map((c) => {
                  const v = r.figures[c.key];
                  const flagged = c.flag?.(r.figures);
                  return (
                    <td key={c.key} className="r">
                      <button className={`figure ${flagged ? "crit strong" : ""}`} onClick={() => onOpen(`${r.building}: ${c.label} ${c.fmt(v)}`, c.key === "callout_rate" ? [...(r.refs.callout_shifts ?? []), ...(r.refs.scheduled_shifts ?? [])] : r.refs[c.key === "gross_margin_pct" ? "gross_margin" : c.key] ?? [])}>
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
    </Card>
  );
}
