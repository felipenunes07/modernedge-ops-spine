import { useState, type ReactNode } from "react";
import { useScreenScope } from "./useScreenScope";
import { Absence, ArBucket, api, MetricProof, kpiProof, KpiRow, Ref, RunInfo } from "./api";
import { MonthlyFindings } from "./MonthlyFindings";
import { payrollOutcome } from "./Absences";
import { Comparison } from "./Comparison";
import { KpiTable } from "./KpiTable";
import { Casebook } from "./Casebook";
import { DailyChart, PortfolioHeader, HeroStat } from "./Story";
import { Card, Code, CODE_LABEL, Icon, money, money0, OpenRefs, pct, SourcesLink, useTip } from "./ui";
import { InfoAction, InfoMark, MetricHelp } from "./MetricInfo";
import { Loadable, useLoad } from "./useLoad";

type Nav = { building: (name: string) => void; absences: (filter: { building?: string; date?: string; code?: string }) => void; journey: (id: number) => void };
type PortfolioNav = Nav & { billing: (building?: string) => void; review: () => void; quality: () => void };
type Alert = { tone: "crit" | "warn" | "info"; title: string; sub: string; refs: Ref[]; proof?: MetricProof; destination?: { page: "buildings" | "billing"; building: string } | { page: "review" | "quality" } };

const n = (v: string | number) => Number(v);
const BUCKET_LABEL: Record<string, string> = { current: "Not yet due", "1_30": "1 to 30 days", "31_60": "31 to 60 days", "61_90": "61 to 90 days", over_90: "Over 90 days" };

function buildAlerts(rows: KpiRow[], ar: ArBucket[], run: RunInfo | null, records: Absence[] | null): Alert[] {
  const out: Alert[] = [];
  for (const r of rows) {
    const f = r.figures;
    if (f.unbilled_coverage_count > 0) out.push({ tone: "crit", title: f.unbilled_coverage_dollars === "" ? "Unbilled coverage awaiting pricing" : `${money(f.unbilled_coverage_dollars)} in unbilled coverage`, sub: `${r.building}: ${f.unbilled_coverage_count} covered shift${f.unbilled_coverage_count > 1 ? "s" : ""} without a matched invoice`, destination: { page: "billing", building: r.building }, refs: r.refs.unbilled_coverage_count ?? [], proof: kpiProof(r, "unbilled_coverage_dollars") });
    if (f.headcount_variance < 0) out.push({ tone: "crit", title: `${r.building} is short ${-f.headcount_variance} post${f.headcount_variance < -1 ? "s" : ""}`, sub: `${f.active_headcount} permanent staff against ${f.contracted_headcount} contracted posts`, destination: { page: "buildings", building: r.building }, refs: r.refs.headcount_variance ?? [] });
    if (r.refs.fill_rate?.length && n(f.fill_rate) < 0.8) out.push({ tone: "warn", title: `${r.building} left ${pct(1 - n(f.fill_rate), 0)} of open shifts unfilled`, sub: `Fill rate ${pct(f.fill_rate)} on dispatch postings`, destination: { page: "buildings", building: r.building }, refs: r.refs.fill_rate ?? [], proof: { kind: "operations", metric: "fill_rate", building: r.building, initial: "unfilled" } });
    if (f.gross_margin_pct !== "" && n(f.revenue) !== 0 && n(f.gross_margin_pct) < 0.05) out.push({ tone: "warn", title: `${r.building} earns a ${pct(f.gross_margin_pct)} gross margin`, sub: `${money0(f.revenue)} revenue against ${money0(f.labor_cost)} labor`, destination: { page: "buildings", building: r.building }, refs: r.refs.gross_margin ?? [], proof: kpiProof(r, "gross_margin_pct") });
  }
  for (const t of run?.ties ?? []) if (!t.ok) out.push({ tone: t.exact ? "crit" : "warn", title: `${t.scope} · ${t.check} differs by ${money(Math.abs(n(t.diff)))}`, sub: t.wage_variance?.summary ?? `${t.left_label} ${money0(t.left)} vs ${t.right_label} ${money0(t.right)}`, destination: { page: "quality" }, refs: [...(t.wage_variance?.transfers.flatMap(move => move.refs) ?? []), ...(t.refs ?? [])] });
  const over90 = ar.find((b) => b.bucket === "over_90");
  if (over90 && over90.open_amount > 0) out.push({ tone: "warn", title: `${money(over90.open_amount)} receivable over 90 days`, sub: "Oldest open invoices across both legal entities", refs: over90.refs ?? [] });
  const waiting = records?.filter(a => ["held", "deciding"].includes(payrollOutcome(a).key));
  const held = waiting?.length ?? run?.summary.held ?? 0;
  if (held) out.push({ tone: "info", title: `${held} payroll ${held === 1 ? "case" : "cases"} awaiting review`, sub: "Payroll submission is on hold for review", destination: { page: "review" }, refs: waiting?.map(a => ({ source: a.source, ref: a.source_ref })) ?? [] });
  const order = { crit: 0, warn: 1, info: 2 };
  return out.sort((a, b) => order[a.tone] - order[b.tone]);
}

function MoneyFlow({ rows, onOpen, go }: { rows: KpiRow[]; onOpen: OpenRefs; go: Nav }) {
  const amounts = rows.flatMap(r => [n(r.figures.revenue), n(r.figures.labor_cost)]);
  const low = Math.min(0, ...amounts), high = Math.max(0, ...amounts);
  const span = high - low || 1;
  const measures = [["revenue", "Revenue"], ["labor_cost", "Labor cost"]] as const;
  return <Card title="Revenue and labor cost" sub="Service-month invoice revenue and labor expense on the same dollar scale."
    actions={<div className="legend"><span><i className="seg-margin"/>Revenue</span><span><i className="seg-labor"/>Labor cost</span></div>}>
    <div className="exec-finance-head"><span>Building</span><span>Revenue / labor</span><span>Gross profit</span></div>
    {[...rows].sort((a,b) => n(b.figures.revenue) - n(a.figures.revenue)).map(row => {
      const f = row.figures;
      return <div className="exec-finance-row" key={row.building}>
        <button className="building-name" onClick={() => go.building(row.building)}><strong translate="no">{row.building}</strong>
          <small>{row.pricing === "COST_PLUS" ? "Cost plus" : "Fixed fee"} · {row.client}</small></button>
        <div className="exec-finance-measures">{measures.map(([key,label]) => {
          const raw = f[key], value = n(raw);
          return <button key={key} aria-haspopup="dialog" aria-label={`${row.building}, ${label}, ${money(raw)}. View calculation and sources`}
            onClick={() => onOpen(`${row.building} · ${label} · ${money(raw)}`, row.refs[key] ?? [], kpiProof(row, key))}>
            <span className="exec-finance-track" aria-hidden="true">{raw !== "" && <i className={key === "revenue" ? "seg-margin" : "seg-labor"}
              style={{left: `${(Math.min(0,value) - low) / span * 100}%`, width: `${Math.abs(value) / span * 100}%`}}/>}</span>
            <span className="metric-figure">{raw === "" ? "Pending" : money0(raw)}<InfoMark/></span>
          </button>;
        })}</div>
        <button className="figure exec-gross-profit" aria-haspopup="dialog" aria-label={row.building + " gross profit calculation and sources"} onClick={() => onOpen(`${row.building} · gross profit`, row.refs.gross_margin ?? [], kpiProof(row, "gross_margin"))}>
          <span className="metric-figure">{f.gross_margin === "" ? "Pending" : money(f.gross_margin)}<InfoMark/></span>
          <small>{f.gross_margin_pct === "" ? "Shared department" : n(f.revenue) ? `${pct(f.gross_margin_pct)} margin` : "No revenue"}</small>
        </button>
      </div>;
    })}
    {!rows.length && <p className="empty">No financial records for this period.</p>}
  </Card>;
}

function Attention({ alerts, onOpen, go }: { alerts: Alert[]; onOpen: OpenRefs; go: PortfolioNav }) {
  const [all, setAll] = useState(false);
  const shown = all ? alerts : alerts.slice(0, 3);
  return (
    <Card className="exec-attention" title="Needs attention" sub={`${alerts.length} items this month`}>
      <ul className={`alerts ${all ? "expanded" : ""}`}>
        {shown.map((a, i) => (
          <li key={i} className={`alert a-${a.tone}`}>
            <span className="alert-ico"><Icon name={a.tone === "info" ? "info" : "alert"} size={13} /></span>
            <div>
              <div className="alert-title">{a.destination ? <button className="alert-action" onClick={() => {
                const target = a.destination!;
                if (target.page === "buildings") go.building(target.building);
                else if (target.page === "billing") go.billing(target.building);
                else go[target.page]();
              }}>{a.title}<Icon name="arrow" size={12}/></button> : a.title}</div>
              <div className="alert-sub">{a.sub}</div>
            </div>
            {a.proof ? <InfoAction label={a.title} onClick={() => onOpen(a.title,a.refs,a.proof)}/> : a.refs.length > 0 ? <SourcesLink title={a.title} refs={a.refs} onOpen={(title, refs) => onOpen(title, refs, a.proof)} /> : null}
          </li>
        ))}
        {alerts.length === 0 && <li className="empty">Nothing needs attention.</li>}
      </ul>
      {alerts.length > 1 && <button className={`link small exec-all-alerts ${alerts.length <= 3 ? "summary-only" : ""}`} aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${alerts.length} items`}</button>}
    </Card>
  );
}

function StaffingTable({ rows, go, onOpen }: { rows: KpiRow[]; go: Nav; onOpen: OpenRefs }) {
  const ordered = [...rows].sort((a, b) => a.figures.headcount_variance - b.figures.headcount_variance || Number(b.figures.overtime_hours) - Number(a.figures.overtime_hours));
  return <Card flush title="Staffing by building" sub="Largest staffing deficits first. Ties are ordered by overtime hours.">
    <div className="table-wrap"><table className="t">
      <thead><tr><th>Building</th><th className="r">Active / contract</th><th className="r">Staffing gap</th><th className="r">Dispatch fill</th><th className="r">Overtime</th></tr></thead>
      <tbody>{ordered.map(r => {
        const f = r.figures;
        const cell = (label: string, key: keyof KpiRow["refs"], value: string) => <button className="figure metric-figure" aria-haspopup="dialog" aria-label={r.building + ", " + label + ", " + value + ". View calculation and sources"} onClick={() => onOpen(`${r.building} · ${label}`, r.refs[key] ?? [], kpiProof(r, key))}>{value}<InfoMark/></button>;
        const delta = f.headcount_variance;
        return <tr key={r.building}>
          <td><button className="building-name" onClick={() => go.building(r.building)}><strong>{r.building}</strong></button></td>
          <td className="r">{cell("Staffing", "headcount_variance", `${f.active_headcount} / ${f.contracted_headcount}`)}</td>
          <td className={`r ${delta < 0 ? "deficit" : ""}`}>{cell("Staffing variance", "headcount_variance", delta === 0 ? "At contract" : `${Math.abs(delta)} ${delta < 0 ? "below" : "above"}`)}</td>
          <td className="r">{cell("Fill rate", "fill_rate", r.refs.fill_rate?.length ? pct(f.fill_rate) : "No postings")}</td>
          <td className="r">{cell("Overtime hours", "overtime_hours", `${Number(f.overtime_hours)} h`)}</td>
        </tr>;
      })}</tbody>
    </table></div>
  </Card>;
}

function CalloutHeatmap({ rows, absences, serviceMonth, go }: { rows: KpiRow[]; absences: Absence[]; serviceMonth?: string; go: Nav }) {
  const dates = absences.flatMap(a => a.date ? [a.date] : []).sort();
  const period = serviceMonth || dates[0]?.slice(0, 7) || "";
  const [y, m] = period.split("-").map(Number);
  const weekdays: string[] = [];
  if (y) for (let d = new Date(y, m - 1, 1); d.getMonth() === m - 1; d.setDate(d.getDate() + 1)) {
    if (d.getDay() !== 0 && d.getDay() !== 6) weekdays.push(`${period}-${String(d.getDate()).padStart(2, "0")}`);
  }
  const cell = new Map<string, Absence[]>();
  for (const a of absences) if (a.building && a.date) cell.set(`${a.building}|${a.date}`, [...(cell.get(`${a.building}|${a.date}`) ?? []), a]);
  const { tip, bind } = useTip<string>();
  const cols = `150px repeat(${weekdays.length}, minmax(22px, 1fr))`;
  return (
    <Card title="Call-outs across the month" sub="Call-outs by building and working day. Select a date to inspect absence records."
      actions={<div className="legend"><span><i style={{ background: "var(--heat-0)", border: "1px solid var(--line)" }} />0</span><span><i style={{ background: "var(--heat-1)" }} />1</span><span><i style={{ background: "var(--heat-2)" }} />2</span><span><i style={{ background: "var(--heat-3)" }} />3+</span></div>}>
      <div className="table-wrap">
        <div className="heat" style={{ gridTemplateColumns: cols, minWidth: 150 + weekdays.length * 24 }}>
          <span />
          {weekdays.map((d) => <span key={d} className={`heat-col ${new Date(`${d}T12:00`).getDay() === 1 ? "heat-week" : ""}`}>{Number(d.slice(8))}</span>)}
          {rows.map((r) => (
            <FragmentRow key={r.building} name={r.building}>
              {weekdays.map((d) => {
                const list = cell.get(`${r.building}|${d}`) ?? [];
                const k = `${r.building}|${d}`;
                return (
                  <span key={d} className="tip-host">
                    <button disabled={!list.length} className={`heat-cell h${Math.min(list.length, 3)}`} style={{ width: "100%" }} {...bind(k)}
                      aria-label={`${r.building} ${d}: ${list.length} absent`}
                      onClick={() => list.length === 1 ? go.journey(list[0].id) : list.length > 1 && go.absences({ building: r.building, date: d })}>
                      {list.length > 0 ? list.length : ""}
                    </button>
                    {tip === k && (
                      <span className="tip" role="tooltip">
                        <b>{r.building}</b> · {new Date(`${d}T12:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}<br />
                        {list.length === 0 ? <span className="tip-sub">No call-outs</span> : list.map((a) => <span key={a.id} style={{ display: "block" }}>{a.employee_name ?? "Unidentified"} · {a.code || "Uncoded"} · {payrollOutcome(a).label}</span>)}
                      </span>
                    )}
                  </span>
                );
              })}
            </FragmentRow>
          ))}
        </div>
      </div>
    </Card>
  );
}

function FragmentRow({ name, children }: { name: string; children: ReactNode }) {
  return <><span className="heat-name">{name}</span>{children}</>;
}

function Receivables({ ar, onOpen }: { ar: ArBucket[]; onOpen: OpenRefs }) {
  const total = ar.reduce((s, b) => s + b.open_amount, 0);
  const positiveBalance = ar.reduce((s, b) => s + Math.max(0, b.open_amount), 0);
  const tones = ["var(--heat-1)", "var(--heat-2)", "var(--heat-3)", "var(--warn)", "var(--crit)"];
  return (
    <Card title="Receivables by age" sub={`${money(total)} open at period end, both legal entities`}>
      <div className="stackbar" style={{ height: 14, marginBottom: 14 }}>
        {ar.map((b, i) => b.open_amount > 0 && <span key={b.bucket} title={`${BUCKET_LABEL[b.bucket]}: ${money(b.open_amount)}`} style={{ width: `${(b.open_amount / positiveBalance) * 100}%`, background: tones[i] }} />)}
      </div>
      <table className="t">
        <tbody>
          {ar.map((b, i) => (
            <tr key={b.bucket}>
              <td><span className="legend"><span><i style={{ background: tones[i] }} />{BUCKET_LABEL[b.bucket] ?? b.bucket}</span></span></td>
              <td className="r"><button className="figure metric-figure" aria-haspopup="dialog" aria-label={BUCKET_LABEL[b.bucket] + " receivables. View calculation and sources"} onClick={() => onOpen(`Receivables ${BUCKET_LABEL[b.bucket]}: ${money(b.open_amount)}`, b.refs ?? [], {kind:"figure",metric:"ar_aging",value:b.open_amount,scope:BUCKET_LABEL[b.bucket]})}>{money(b.open_amount)}<InfoMark/></button></td>
              <td className="r muted small">{total ? pct(b.open_amount / total, 0) : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

const sections = [
  { label: "Performance", slug: "" }, { label: "Workforce", slug: "workforce" },
  { label: "Financials", slug: "financials" }, { label: "Call-out journey", slug: "journey" },
  { label: "All KPIs", slug: "kpis" },
];

export function Overview({ run, onOpen, go, slug }: { run: RunInfo | null; onOpen: OpenRefs; go: PortfolioNav; slug?: string }) {
  const section = (sections.find(item => item.slug === slug) ?? sections[0]).label;
  const kpis = useLoad(api.kpis);
  const absences = useLoad(api.absences);
  const monthName = run ? new Date(run.period + "-15T12:00").toLocaleDateString("en-US", { month: "long", year: "numeric" }) : "";
  useScreenScope("overview", { tab: section, period: run?.period, building_count: kpis.data?.buildings.length });
  const portfolioNav = <nav className="analysis-nav" aria-label="Portfolio analysis">
    {sections.map(item => <button key={item.label} aria-pressed={section === item.label}
      onClick={() => { location.hash = item.slug ? "/overview/" + item.slug : "/overview"; }}>{item.label}</button>)}
  </nav>;
  const investigating = section === "Call-out journey";
  const snapshot = !kpis.loading && !kpis.error ? kpis.data?.buildings : undefined;
  const dispatch = snapshot?.every(r => Number.isInteger(r.figures.postings) && Number.isInteger(r.figures.filled_postings))
    ? {
      eligible:snapshot.reduce((n,r) => n + r.figures.postings,0),
      filled:snapshot.reduce((n,r) => n + r.figures.filled_postings,0),
      refs:snapshot.flatMap(r => r.refs.fill_rate ?? []),
    } : null;
  return <div className="stack portfolio exec-report">
    <Loadable state={kpis} what="the portfolio">
      {(d) => {
        const rows = d.buildings;
        const sum = (k: keyof KpiRow["figures"]) => rows.reduce((s, r) => s + n(r.figures[k] as string | number), 0);
        const refs = (k: keyof KpiRow["refs"]) => rows.flatMap((r) => r.refs[k] ?? []);
        const revenue = sum("revenue");
        const laborTie = run?.ties.find((t) => t.check === "labor cost");
        const sharedLabor = rows.some((r) => r.figures.labor_cost === "");
        const labor = sharedLabor && laborTie ? Number(laborTie.right) : sum("labor_cost");
        const margin = revenue - labor;
        const marginText = sharedLabor && !laborTie ? "Pending allocation" : revenue ? pct(margin / revenue) : "No revenue";
        const callouts = sum("callout_shifts"), scheduled = sum("scheduled_shifts");
        const unbilled = rows.some(r => r.figures.unbilled_coverage_dollars === "") ? "" : sum("unbilled_coverage_dollars"), unbilledN = sum("unbilled_coverage_count");
        const alerts = buildAlerts(rows, d.ar_aging, run, absences.data);
        const understaffed = rows.filter(row => row.figures.headcount_variance < 0);
        const shortages = understaffed.reduce((total, row) => total - row.figures.headcount_variance, 0);
        const pastDue = d.ar_aging.filter(bucket => bucket.bucket !== "current");
        const overdue = pastDue.reduce((total, bucket) => total + bucket.open_amount, 0);
        const stats: HeroStat[] = [
          { label: "Revenue", value: money0(revenue), sub: "Invoiced for the service month", title: `Revenue ${money(revenue)}`, proof: {kind: "figure", metric: "revenue", value: revenue, tie: run?.ties.find(t => t.check === "revenue" && t.scope === "all buildings")}, refs: refs("revenue") },
          { label: "Gross margin", value: marginText, sub: sharedLabor && !laborTie ? "Shared ledger department" : `${money0(margin)} after ${money0(labor)} labor`, title: "Portfolio gross margin", proof: { kind: "margin", metric: "gross_margin_pct", revenue, labor: sharedLabor && !laborTie ? "" : labor, pooled: sharedLabor }, refs: sharedLabor && laborTie ? [...refs("revenue"), ...laborTie.refs] : refs("gross_margin") },
          { label: "Call-out rate", value: scheduled ? pct(callouts / scheduled) : "No shifts", sub: `${callouts} of ${scheduled} scheduled shifts`, title: "Call-outs / scheduled shifts", proof: {kind:"operations",metric:"callout_rate"}, refs: [...refs("callout_shifts"), ...refs("scheduled_shifts")] },
          { label: "Unbilled coverage", value: unbilled === "" ? "Pending pricing" : money0(unbilled), sub: `${unbilledN} covered shift${unbilledN === 1 ? "" : "s"} awaiting billing`, tone: unbilledN ? "warn" : undefined, title: unbilled === "" ? "Unbilled coverage awaiting pricing" : `Unbilled coverage · ${money(unbilled)}`, refs: refs("unbilled_coverage_count"), proof: { kind: "coverage", amount: unbilled } },
        ];
        return (
          <>
            <PortfolioHeader month={monthName} buildings={rows.length} clients={d.clients.length} stats={stats} onOpen={onOpen} />
            {!investigating && portfolioNav}
            {section === "Performance" && <>
              <div className="exec-decision-grid">
                <KpiTable compact rows={rows} onOpen={onOpen} onBuilding={go.building}/>
                <div className="exec-findings"><MonthlyFindings onOpen={onOpen}/><details className="exec-alerts-disclosure"><summary>All portfolio alerts ({alerts.length})</summary><Attention alerts={alerts} onOpen={onOpen} go={go}/></details></div>
              </div>
              <section className="exec-position exec-four-measures" aria-label="Portfolio operating position">
                <button aria-haspopup="dialog" aria-label="Dispatch fill rate. View calculation and sources" onClick={() => onOpen("Portfolio dispatch fill rate", refs("fill_rate"), {kind:"operations",metric:"fill_rate"})}>
                  <span className="metric-inline-label">Dispatch fill rate <InfoMark/></span><strong>{!dispatch ? "View rate" : dispatch.eligible ? pct(dispatch.filled / dispatch.eligible) : "No postings"}</strong>
                  <small>{dispatch ? dispatch.filled + " of " + dispatch.eligible + " eligible postings" : "Inspect dispatch postings"}</small>
                </button>
                <div className="metric-with-help"><button onClick={() => { location.hash = "/overview/workforce"; }}>
                  <span>Staffing shortfall</span><strong>{shortages} {shortages === 1 ? "post" : "posts"}</strong>
                  <small>{understaffed.length} of {rows.length} buildings below contract</small>
                </button><MetricHelp label="Staffing shortfall" value={shortages + " posts"} definition={`For each building below contract, subtract its active permanent staff from its contracted posts. Add those gaps across the ${understaffed.length} affected buildings. Surplus posts at other sites do not offset these shortages.`} refs={understaffed.flatMap(r => r.refs.headcount_variance ?? [])} onOpen={onOpen}/></div>
                <button aria-haspopup="dialog" aria-label="Overtime wages. View calculation and sources" onClick={() => onOpen("Portfolio overtime wages", refs("overtime_dollars"), {kind:"figure", metric:"overtime_dollars", value:sum("overtime_dollars")})}>
                  <span className="metric-inline-label">Overtime wages <InfoMark/></span><strong>{money0(sum("overtime_dollars"))}</strong>
                  <small>{sum("overtime_hours")} coverage hours</small>
                </button>
                <div className="metric-with-help"><button onClick={() => { location.hash = "/overview/financials"; }}>
                  <span>Past-due receivables</span><strong>{money0(overdue)}</strong>
                  <small>Net balance after the due date</small>
                </button><InfoAction label="past-due receivables" onClick={()=>onOpen("Past-due receivables",pastDue.flatMap(b=>b.refs),{kind:"figure",metric:"ar_aging",value:overdue,scope:"All past-due age bands"})}/></div>
              </section>
              <Comparison rows={rows} onOpen={onOpen} onBuilding={go.building} />
            </>}
            {section === "Workforce" && <>
            <Loadable state={absences} what="call-outs">{(list) => <DailyChart absences={list} onDay={(date) => go.absences({ date })} />}</Loadable>

            <StaffingTable rows={rows} go={go} onOpen={onOpen} />

            <Loadable state={absences} what="call-outs">{(list) => <CalloutHeatmap rows={rows} absences={list} serviceMonth={run?.period} go={go} />}</Loadable>

              <Card title="Absence codes" sub="Article 14 decisions for this service month">
                <Loadable state={absences} what="payroll">{(list) => {
                  const codes = new Map<string, number>();
                  list.forEach((a) => a.code && codes.set(a.code, (codes.get(a.code) ?? 0) + 1));
                  const max = Math.max(...codes.values(), 1);
                  const outcomes = new Map<string, number>();
                  for (const absence of list) {
                    const { label } = payrollOutcome(absence);
                    outcomes.set(label, (outcomes.get(label) ?? 0) + 1);
                  }
                  return (
                    <div className="stack" style={{ gap: 8 }}>
                      {[...codes.entries()].sort((a, b) => b[1] - a[1]).map(([c, k]) => (
                        <button key={c} className="money-row" style={{ gridTemplateColumns: "150px 1fr 40px" }} onClick={() => go.absences({ code: c })}>
                          <span className="small"><Code code={c} /> <span className="muted">{CODE_LABEL[c] ?? c}</span></span>
                          <span className="stackbar" style={{ height: 10 }}><span className="seg-margin" style={{ width: `${(k / max) * 100}%` }} /></span>
                          <span className="r tnum strong">{k}</span>
                        </button>
                      ))}
                      <div className="small muted" style={{ marginTop: 4 }}>
                        {[...outcomes].map(([label, count]) => `${count} ${label.toLowerCase()}`).join(" · ") || "No absence records this month."}
                      </div>
                    </div>
                  );
                }}</Loadable>
              </Card>
            </>}
            {section === "All KPIs" && <KpiTable rows={rows} onOpen={onOpen} onBuilding={go.building} />}
            {section === "Financials" && <>
            <MoneyFlow rows={rows} onOpen={onOpen} go={go} />

            <Receivables ar={d.ar_aging} onOpen={onOpen} />
            </>}
          </>
        );
      }}
    </Loadable>
    {investigating && <>
      {portfolioNav}
      <Loadable state={absences} what="call-outs">{records => <Casebook absences={records} month={monthName} dispatch={dispatch}
        exceptions={run?.summary.exceptions} onJourney={go.journey} onOpen={onOpen}/>}</Loadable>
    </>}
  </div>;
}
