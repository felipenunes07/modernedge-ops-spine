import { useState } from "react";
import { useScreenScope, searchResults } from "./useScreenScope";
import { kpiProof, KpiFigures, KpiRow } from "./api";
import { Card, money, pct, type OpenRefs } from "./ui";
import { InfoMark } from "./MetricInfo";
import "./executive.css";

type Metric = Exclude<keyof KpiFigures, "building">;
type Family = "Summary" | "Financial" | "Workforce" | "Billing" | "All metrics";
type Column = { label: string; family: Family; format: (value: string | number) => string; definition: string };

const columns: Record<Metric, Column> = {
  contracted_headcount: { label: "Contracted", family: "Workforce", format: String, definition: "Contracted day and night posts at month end" },
  active_headcount: { label: "Active staff", family: "Workforce", format: String, definition: "Permanent employees assigned at month end" },
  headcount_variance: { label: "Staffing gap", family: "Workforce", format: v => Number(v) > 0 ? `+${v}` : String(v), definition: "Active staff minus contracted posts" },
  scheduled_shifts: { label: "Scheduled", family: "Workforce", format: String, definition: "Scheduled weekday shifts for assigned permanent employees" },
  callout_shifts: { label: "Call-outs", family: "Workforce", format: String, definition: "Call-out shifts by scheduled permanent employees" },
  callout_rate: { label: "Call-out rate", family: "Workforce", format: pct, definition: "Call-out shifts divided by scheduled shifts" },
  fill_rate: { label: "Dispatch fill", family: "Workforce", format: pct, definition: "Filled dispatch postings divided by non-cancelled postings" },
  overtime_hours: { label: "OT hours", family: "Workforce", format: v => Number(v).toLocaleString("en-US"), definition: "Hours worked on overtime coverage postings" },
  overtime_dollars: { label: "OT wages", family: "Financial", format: money, definition: "Wages for overtime coverage postings" },
  revenue: { label: "Revenue", family: "Financial", format: money, definition: "Invoice lines attributed to the service month" },
  labor_cost: { label: "Labor cost", family: "Financial", format: money, definition: "Labor expense allocated to this building in the general ledger" },
  gross_margin: { label: "Gross profit", family: "Financial", format: money, definition: "Revenue minus ledger labor expense" },
  gross_margin_pct: { label: "Margin", family: "Financial", format: pct, definition: "Gross profit divided by service-month revenue" },
  unbilled_coverage_count: { label: "Unbilled shifts", family: "Billing", format: String, definition: "Filled billable shifts without a matched invoice line" },
  unbilled_coverage_dollars: { label: "Unbilled value", family: "Billing", format: money, definition: "Computed billable value of shifts without a matched invoice line" },
};
const allMetrics = Object.keys(columns) as Metric[];
const summary: Metric[] = ["revenue", "gross_margin_pct", "headcount_variance", "fill_rate", "unbilled_coverage_dollars"];
const families: Family[] = ["Summary", "Financial", "Workforce", "Billing", "All metrics"];

function metricValue(row: KpiRow, metric: Metric) {
  const value = row.figures[metric];
  if (value === "" || (metric === "fill_rate" && !row.refs.fill_rate?.length) ||
    (metric === "callout_rate" && !row.figures.scheduled_shifts) ||
    (metric === "gross_margin_pct" && Number(row.figures.revenue) === 0)) return null;
  return Number(value);
}

function metricCell(row: KpiRow, metric: Metric) {
  const col = columns[metric];
  const value = metricValue(row, metric);
  const label = value !== null ? col.format(row.figures[metric]) : row.figures[metric] === "" ? "Pending" :
    metric === "fill_rate" ? "No postings" : metric === "gross_margin_pct" ? "No revenue" : "No shifts";
  const refs = metric === "callout_rate" ? [...(row.refs.callout_shifts ?? []), ...(row.refs.scheduled_shifts ?? [])] :
    row.refs[metric === "gross_margin_pct" ? "gross_margin" : metric] ?? [];
  const flagged = value !== null && ((metric === "headcount_variance" && value < 0) || (metric === "fill_rate" && value < .8) ||
    (metric === "gross_margin_pct" && value < .05) || (metric.startsWith("unbilled_coverage_") && value > 0));
  return { label, refs, flagged };
}

export function KpiTable({ rows, onOpen, onBuilding, compact = false }: {
  rows: KpiRow[]; onOpen: OpenRefs; onBuilding: (name: string) => void; compact?: boolean;
}) {
  const [family, setFamily] = useState<Family>(compact ? "Summary" : "Financial");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<{ key: Metric | "building"; ascending: boolean }>({ key: "revenue", ascending: false });
  const metrics = family === "Summary" ? summary : family === "All metrics" ? allMetrics : allMetrics.filter(key => columns[key].family === family);
  const term = query.trim().toLocaleLowerCase();
  const largestRevenue = rows.reduce((largest, row) => Math.max(largest, Number(row.figures.revenue)), 0);
  const shown = rows.filter(row => `${row.building} ${row.client}`.toLocaleLowerCase().includes(term)).sort((a, b) => {
    if (sort.key === "building") return a.building.localeCompare(b.building) * (sort.ascending ? 1 : -1);
    const x = metricValue(a, sort.key), y = metricValue(b, sort.key);
    if (x === null || y === null) return Number(x === null) - Number(y === null) || a.building.localeCompare(b.building);
    return (x - y) * (sort.ascending ? 1 : -1) || a.building.localeCompare(b.building);
  });
  useScreenScope("scorecard", { tab: family, sort: sort.key, sort_order: sort.ascending ? "ascending" : "descending",
    ...searchResults(term, shown, "matching_buildings", row => row.building) });
  function header(key: Metric | "building") {
    const label = key === "building" ? "Building" : columns[key].label;
    const active = sort.key === key;
    return <th key={key} scope="col" className={key === "building" ? "" : "r"}
      aria-sort={active ? (sort.ascending ? "ascending" : "descending") : undefined}>
      <button className="exec-sort" title={key === "building" ? "Sort buildings by name" : columns[key].definition}
        onClick={() => setSort({ key, ascending: active ? !sort.ascending : key === "building" || key === "headcount_variance" })}>
        {label}<span aria-hidden="true">{active ? (sort.ascending ? "↑" : "↓") : "↕"}</span>
      </button>
    </th>;
  }
  function changeFamily(next: Family) {
    setFamily(next);
    if (sort.key !== "building" && next !== "All metrics" && !(next === "Summary" ? summary.includes(sort.key) : columns[sort.key].family === next)) {
      const key = next === "Workforce" ? "headcount_variance" : next === "Billing" ? "unbilled_coverage_dollars" : "revenue";
      setSort({ key, ascending: key === "headcount_variance" });
    }
  }
  return <Card flush className={`kpi-table exec-scorecard ${compact ? "exec-compact" : ""}`}
    title={compact ? "Building performance" : "KPIs by building"}
    sub={compact ? "Monthly financial and staffing results" : "Select a figure to inspect its source records."}
    actions={!compact && <input type="search" placeholder="Find a building or client" aria-label="Find a building or client" value={query} onChange={e => setQuery(e.target.value)} />}>
    {!compact && <nav className="register-tabs" aria-label="KPI column family">
      {families.map(f => <button key={f} aria-pressed={f === family} onClick={() => changeFamily(f)}>{f}</button>)}
    </nav>}
    <div className="table-wrap" role="region" aria-label={compact ? "Building performance table" : "Building KPI table"} tabIndex={0}>
      <table className="t">
        <thead><tr>{header("building")}{metrics.map(header)}</tr></thead>
        <tbody>{shown.map(row => <tr key={row.building}>
          <td><button className="building-name" onClick={() => onBuilding(row.building)}><strong translate="no">{row.building}</strong>
            <small>{compact ? row.client : `${row.client} · ${row.pricing === "COST_PLUS" ? "Cost plus" : "Fixed fee"}`}</small></button></td>
          {metrics.map(key => {
            const { label, flagged, refs } = metricCell(row, key);
            const figure = <button aria-haspopup="dialog" className={`figure metric-figure ${flagged ? "exec-exception" : ""}`}
              title={columns[key].definition} aria-label={`${row.building}, ${columns[key].label}, ${label}. View calculation, definition and sources`}
              onClick={() => onOpen(`${row.building} · ${columns[key].label} · ${label}`, refs, kpiProof(row, key))}>{label}<InfoMark/></button>;
            return <td className="r" key={key}>{compact && key === "revenue" && Number(row.figures.revenue) > 0 ?
              <span className="exec-revenue">{figure}<span className="exec-revenue-track" aria-hidden="true"><i style={{ width: `${Number(row.figures.revenue) / largestRevenue * 100}%` }}/></span></span>
              : figure}</td>;
          })}
        </tr>)}
        {!shown.length && <tr><td className="empty" colSpan={metrics.length + 1}>{rows.length ? "No buildings match this search." : "No buildings in this service period."}</td></tr>}
        </tbody>
      </table>
    </div>
    <footer className="exec-table-foot"><span>{shown.length} {shown.length === 1 ? "building" : "buildings"}</span>
      <span>Sorted by {sort.key === "building" ? "building" : columns[sort.key].label.toLowerCase()} {sort.ascending ? "↑" : "↓"}</span></footer>
  </Card>;
}
