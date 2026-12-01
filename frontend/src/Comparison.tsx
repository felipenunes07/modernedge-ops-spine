import { useState } from "react";
import { KpiRow } from "./api";
import { Card, Icon, money, OpenRefs, pct } from "./ui";

const measures = {
  revenue: { label: "Revenue", format: money, refs: ["revenue"] },
  gross_margin_pct: { label: "Gross margin", format: pct, refs: ["gross_margin"] },
  callout_rate: { label: "Call-out rate", format: pct, refs: ["callout_shifts", "scheduled_shifts"] },
  unbilled_coverage_dollars: { label: "Unbilled coverage", format: money, refs: ["unbilled_coverage_count"] },
} as const;
type Measure = keyof typeof measures;

export function Comparison({ rows, onOpen, onBuilding }: { rows: KpiRow[]; onOpen: OpenRefs; onBuilding: (name: string) => void }) {
  const [measure, setMeasure] = useState<Measure>("revenue");
  const spec = measures[measure];
  const ranked = [...rows].sort((a, b) => {
    const x = a.figures[measure], y = b.figures[measure];
    return Number(x === "") - Number(y === "") || Number(y) - Number(x) || a.building.localeCompare(b.building);
  });
  const values = ranked.map(r => Number(r.figures[measure]));
  const low = Math.min(0, ...values), high = Math.max(0, ...values);
  const span = high - low || 1;
  const zero = -low / span * 100;

  const first = ranked.find(row => row.figures[measure] !== "");
  let summary = "No reported values for this metric.";
  if (first) {
    const top = first.figures;
    if (measure === "revenue" || measure === "unbilled_coverage_dollars") {
      const total = values.reduce((sum, value) => sum + value, 0);
      const metric = measure === "revenue" ? "portfolio revenue" : "unbilled coverage";
      summary = total > 0 ? `${first.building} accounts for ${pct(Number(top[measure]) / total)} of ${metric}.` : `Total ${metric} is ${money(total)}.`;
    } else if (measure === "callout_rate") {
      summary = `${first.building} recorded ${top.callout_shifts} call-out shifts out of ${top.scheduled_shifts} scheduled.`;
    } else {
      summary = `${first.building} earned ${money(top.gross_margin)} in gross margin on ${money(top.revenue)} of revenue.`;
    }
  }

  return <Card className="comparison" title="Building comparison" sub={summary}
    actions={<select aria-label="Comparison metric" value={measure} onChange={e => setMeasure(e.target.value as Measure)}>
      {Object.entries(measures).map(([key, item]) => <option value={key} key={key}>{item.label}</option>)}
    </select>}>
    <div className="compare-label"><span>Building / client</span><span>{spec.label}</span></div>
    {ranked.map((r, i) => {
      const raw = r.figures[measure];
      const value = Number(raw);
      const label = raw === "" ? "Pending allocation" : spec.format(raw);
      const refs = spec.refs.flatMap(key => r.refs[key] ?? []);
      return <div className="compare-row" key={r.building}>
        <button className="building-name" onClick={() => onBuilding(r.building)}>
          <strong>{r.building}</strong><small>{r.client}</small>
        </button>
        <div className="compare-track" aria-hidden="true">
          {low < 0 && <i className="zero" style={{left: `${zero}%`}}/>}
          {raw !== "" && <i className={value < 0 ? "negative" : i === 0 ? "leading" : ""} style={{left: `${zero + Math.min(0, value) / span * 100}%`, width: `${Math.abs(value) / span * 100}%`}}/>}
        </div>
        <button className="compare-value" aria-label={`${r.building}, ${spec.label}, ${label}. View sources`} onClick={() => onOpen(`${r.building} · ${spec.label} · ${label}`, refs)}>{label}<Icon name="link" size={12}/></button>
      </div>;
    })}
    {!rows.length && <p className="empty">No buildings in this service period.</p>}
  </Card>;
}
