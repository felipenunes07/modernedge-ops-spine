import { useState } from "react";
import { useScreenScope } from "./useScreenScope";
import { kpiProof, KpiRow } from "./api";
import { Card, money, OpenRefs, pct } from "./ui";
import { InfoMark } from "./MetricInfo";

const measures = {
  gross_margin_pct: { label: "Gross margin", format: pct, refs: ["gross_margin"], lowestFirst: true },
  revenue: { label: "Revenue", format: money, refs: ["revenue"], lowestFirst: false },
  callout_rate: { label: "Call-out rate", format: pct, refs: ["callout_shifts", "scheduled_shifts"], lowestFirst: false },
  fill_rate: { label: "Dispatch fill", format: pct, refs: ["fill_rate"], lowestFirst: true },
  overtime_hours: { label: "Overtime hours", format: (v: string | number) => `${Number(v)} h`, refs: ["overtime_hours"], lowestFirst: false },
  unbilled_coverage_dollars: { label: "Unbilled coverage", format: money, refs: ["unbilled_coverage_dollars"], lowestFirst: false },
} as const;
type Measure = keyof typeof measures;

function unavailable(row: KpiRow, measure: Measure) {
  if (row.figures[measure] === "") return measure === "unbilled_coverage_dollars" ? "Pending pricing" : "Pending allocation";
  if (measure === "fill_rate" && !row.refs.fill_rate?.length) return "No postings";
  if (measure === "callout_rate" && !row.figures.scheduled_shifts) return "No shifts";
  if (measure === "gross_margin_pct" && !Number(row.figures.revenue)) return "No revenue";
  return null;
}

export function Comparison({ rows, onOpen, onBuilding }: { rows: KpiRow[]; onOpen: OpenRefs; onBuilding: (name: string) => void }) {
  const [measure, setMeasure] = useState<Measure>("gross_margin_pct");
  useScreenScope("comparison", { metric: measure, building_count: rows.length });
  const spec = measures[measure];
  const ranked = [...rows].sort((a, b) => Number(Boolean(unavailable(a, measure))) - Number(Boolean(unavailable(b, measure))) ||
    (Number(a.figures[measure]) - Number(b.figures[measure])) * (spec.lowestFirst ? 1 : -1) || a.building.localeCompare(b.building));
  const values = ranked.filter(r => !unavailable(r, measure)).map(r => Number(r.figures[measure]));
  const low = Math.min(0, ...values), high = Math.max(0, ...values);
  const span = high - low || 1;
  const zero = -low / span * 100;
  const first = ranked.find(row => !unavailable(row, measure));
  let summary = "No reported values for this measure.";
  if (first) {
    const f = first.figures;
    switch (measure) {
      case "gross_margin_pct": summary = `${first.building} has the lowest gross margin at ${pct(f.gross_margin_pct)}, or ${money(f.gross_margin)}.`; break;
      case "fill_rate": summary = `${first.building} has the lowest dispatch fill rate at ${pct(f.fill_rate)}.`; break;
      case "callout_rate": summary = `${first.building} recorded ${f.callout_shifts} call-out shifts out of ${f.scheduled_shifts} scheduled.`; break;
      case "overtime_hours": summary = `${first.building} recorded ${Number(f.overtime_hours)} overtime hours and ${money(f.overtime_dollars)} in overtime wages.`; break;
      default: {
        const total = values.reduce((s, v) => s + v, 0);
        const label = measure === "revenue" ? "portfolio revenue" : "unbilled coverage";
        if (measure === "unbilled_coverage_dollars" && ranked.some(r => r.figures[measure] === "")) { summary = "Some outstanding shifts still need pricing."; break; }
        summary = total > 0 ? `${first.building} accounts for ${pct(Number(f[measure]) / total)} of ${label}.` : `Total ${label} is ${money(total)}.`;
      }
    }
  }
  return <Card className="comparison" title="Building comparison" sub={summary}
    actions={<select aria-label="Comparison metric" value={measure} onChange={e => setMeasure(e.target.value as Measure)}>
      {Object.entries(measures).map(([key, item]) => <option value={key} key={key}>{item.label}</option>)}
    </select>}>
    <div className="compare-label"><span>Building / client</span><span>{spec.label} · {spec.lowestFirst ? "lowest first" : "highest first"}</span></div>
    {ranked.map((r, i) => {
      const raw = r.figures[measure], missing = unavailable(r, measure);
      const value = Number(raw), label = missing ?? spec.format(raw);
      const refs = spec.refs.flatMap(key => r.refs[key] ?? []);
      return <div className="compare-row" key={r.building}>
        <button className="building-name" onClick={() => onBuilding(r.building)}>
          <strong translate="no">{r.building}</strong><small>{r.client}</small>
        </button>
        <div className="compare-track" aria-hidden="true">
          {low < 0 && <i className="zero" style={{left: `${zero}%`}}/>}
          {!missing && <i className={value < 0 ? "negative" : i === 0 ? "leading" : ""} style={{left: `${zero + Math.min(0, value) / span * 100}%`, width: `${Math.abs(value) / span * 100}%`}}/>}
        </div>
        <button className="compare-value" aria-haspopup="dialog" aria-label={`${r.building}, ${spec.label}, ${label}. View calculation, definition and sources`} onClick={() => onOpen(`${r.building} · ${spec.label} · ${label}`, refs, kpiProof(r, measure))}>{label}<InfoMark/></button>
      </div>;
    })}
    {!rows.length && <p className="empty">No buildings in this service period.</p>}
  </Card>;
}
