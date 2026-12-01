import { useState, type ReactNode } from "react";
import { Absence, ArBucket, api, KpiRow, Ref, RunInfo } from "./api";
import { KpiTable } from "./KpiTable";
import { DailyChart, Featured, Hero, HeroStat, pickFeatured, Pipeline } from "./Story";
import { Badge, Card, Code, CODE_LABEL, Icon, Meter, money, money0, moneyShort, OpenRefs, pct, SourcesLink, useTip } from "./ui";
import { Loadable, useLoad } from "./useLoad";

type Nav = { building: (name: string) => void; absences: (filter: { building?: string; date?: string }) => void; journey: (id: number) => void };
type Alert = { tone: "crit" | "warn" | "info"; title: string; sub: string; refs: Ref[] };

const n = (v: string | number) => Number(v);
const BUCKET_LABEL: Record<string, string> = { current: "Not yet due", "1_30": "1 to 30 days", "31_60": "31 to 60 days", "61_90": "61 to 90 days", over_90: "Over 90 days" };

function buildAlerts(rows: KpiRow[], ar: ArBucket[], run: RunInfo | null): Alert[] {
  const out: Alert[] = [];
  for (const r of rows) {
    const f = r.figures;
    if (f.headcount_variance < 0) out.push({ tone: "crit", title: `${r.building} is short ${-f.headcount_variance} post${f.headcount_variance < -1 ? "s" : ""}`, sub: `${f.active_headcount} permanent staff against ${f.contracted_headcount} contracted posts`, refs: r.refs.headcount_variance ?? [] });
    if (f.unbilled_coverage_count > 0) out.push({ tone: "crit", title: `${money(f.unbilled_coverage_dollars)} of coverage never invoiced`, sub: `${r.building}: ${f.unbilled_coverage_count} covered shift${f.unbilled_coverage_count > 1 ? "s" : ""} missing from every invoice`, refs: r.refs.unbilled_coverage_count ?? [] });
    if (n(f.fill_rate) < 0.8) out.push({ tone: "warn", title: `${r.building} left ${pct(1 - n(f.fill_rate), 0)} of open shifts unfilled`, sub: `Fill rate ${pct(f.fill_rate)} on dispatch postings`, refs: r.refs.fill_rate ?? [] });
    if (f.gross_margin_pct && n(f.gross_margin_pct) < 0.05) out.push({ tone: "warn", title: `${r.building} earns a ${pct(f.gross_margin_pct)} gross margin`, sub: `${money0(f.revenue)} revenue against ${money0(f.labor_cost)} labor`, refs: r.refs.gross_margin ?? [] });
  }
  for (const t of run?.ties ?? []) if (!t.ok) out.push({ tone: t.exact ? "crit" : "warn", title: `${t.scope}: ledger wages differ from the roster by ${money0(Math.abs(n(t.diff)))}`, sub: `${t.left_label} ${money0(t.left)} vs ${t.right_label} ${money0(t.right)}`, refs: t.refs ?? [] });
  const over90 = ar.find((b) => b.bucket === "over_90");
  if (over90 && over90.open_amount > 0) out.push({ tone: "warn", title: `${money(over90.open_amount)} receivable over 90 days`, sub: "Oldest open invoices across both legal entities", refs: over90.refs ?? [] });
  if (run && run.summary.held > 0) out.push({ tone: "info", title: `${run.summary.held} absence${run.summary.held > 1 ? "s" : ""} waiting for a reviewer`, sub: "Held, not written to payroll, until a person decides", refs: [] });
  const order = { crit: 0, warn: 1, info: 2 };
  return out.sort((a, b) => order[a.tone] - order[b.tone]);
}

function MoneyFlow({ rows, onOpen, go }: { rows: KpiRow[]; onOpen: OpenRefs; go: Nav }) {
  const max = Math.max(...rows.map((r) => n(r.figures.revenue)), 1);
  const { tip, bind } = useTip<string>();
  return (
    <Card title="Where each building's revenue goes" sub="Revenue split into labor cost and gross margin, service month"
      actions={<div className="legend"><span><i className="seg-labor" />Labor cost</span><span><i className="seg-margin" />Gross margin</span></div>}>
      <div className="money-rows">
        {[...rows].sort((a, b) => n(b.figures.revenue) - n(a.figures.revenue)).map((r) => {
          const f = r.figures;
          const rev = n(f.revenue), labor = n(f.labor_cost), margin = Math.max(0, n(f.gross_margin));
          const width = (rev / max) * 100;
          return (
            <div key={r.building} className="money-row">
              <button className="rowlink" onClick={() => go.building(r.building)}>
                <div className="mr-name">{r.building}</div>
                <div className="mr-sub">{r.pricing === "COST_PLUS" ? "Cost plus" : "Fixed fee"} · {r.client}</div>
              </button>
              {f.labor_cost === "" ? <span className="muted small">Pending GL allocation</span> : <div className="tip-host" style={{ width: `${width}%` }}>
                <div className="stackbar">
                  <span className="seg-labor" style={{ width: `${(labor / rev) * 100}%` }} {...bind(`${r.building}|labor`)} tabIndex={0} role="img" aria-label={`${r.building} labor cost ${money(labor)}`}
                    onClick={() => onOpen(`${r.building}: labor cost ${money(labor)}`, r.refs.labor_cost ?? [])} />
                  <span className="seg-margin" style={{ width: `${(margin / rev) * 100}%` }} {...bind(`${r.building}|margin`)} tabIndex={0} role="img" aria-label={`${r.building} gross margin ${money(margin)}`}
                    onClick={() => onOpen(`${r.building}: gross margin ${money(margin)}`, r.refs.gross_margin ?? [])} />
                </div>
                {tip?.startsWith(`${r.building}|`) && (
                  <div className="tip" role="tooltip">
                    {tip.endsWith("labor") ? <>Labor cost <b>{money(labor)}</b> <span className="tip-sub">({pct(labor / rev)} of revenue)</span></>
                      : <>Gross margin <b>{money(margin)}</b> <span className="tip-sub">({pct(f.gross_margin_pct)})</span></>}
                  </div>
                )}
              </div>}
              <button className="mr-total figure" onClick={() => onOpen(`${r.building}: revenue ${money(rev)}`, r.refs.revenue ?? [])}>
                {money0(rev)}<small>{pct(f.gross_margin_pct)} margin</small>
              </button>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function Attention({ alerts, onOpen, go }: { alerts: Alert[]; onOpen: OpenRefs; go: () => void }) {
  const [all, setAll] = useState(false);
  const shown = all ? alerts : alerts.slice(0, 6);
  return (
    <Card title="Needs attention" sub={`${alerts.length} item${alerts.length === 1 ? "" : "s"}, most serious first`}>
      <ul className="alerts">
        {shown.map((a, i) => (
          <li key={i} className={`alert a-${a.tone}`}>
            <span className="alert-ico"><Icon name={a.tone === "info" ? "info" : "alert"} size={13} /></span>
            <div>
              <div className="alert-title">{a.title}</div>
              <div className="alert-sub">{a.sub}</div>
            </div>
            {a.refs.length > 0 ? <SourcesLink title={a.title} refs={a.refs} onOpen={onOpen} /> : a.tone === "info" ? <button className="link small" onClick={go}>review</button> : null}
          </li>
        ))}
        {alerts.length === 0 && <li className="empty">Nothing needs attention.</li>}
      </ul>
      {alerts.length > 6 && <button className="link small" style={{ marginTop: 8 }} onClick={() => setAll(!all)}>{all ? "Show the 6 most serious" : `Show all ${alerts.length}`}</button>}
    </Card>
  );
}

function BuildingCards({ rows, go }: { rows: KpiRow[]; go: Nav }) {
  return (
    <div className="bcards">
      {rows.map((r) => {
        const f = r.figures;
        const short = f.headcount_variance < 0;
        const issues = (short ? 1 : 0) + (f.unbilled_coverage_count > 0 ? 1 : 0) + (n(f.fill_rate) < 0.8 ? 1 : 0);
        return (
          <button key={r.building} className="bcard" onClick={() => go.building(r.building)}>
            <div className="bcard-head">
              <div>
                <div className="bcard-name">{r.building}</div>
                <div className="bcard-sub">{r.client}</div>
              </div>
              {issues === 0 ? <Badge tone="good" icon="check">On track</Badge> : <Badge tone={short || f.unbilled_coverage_count > 0 ? "crit" : "warn"} icon="alert">{issues} issue{issues > 1 ? "s" : ""}</Badge>}
            </div>
            <div>
              <div className="small" style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                <span className="muted">Staffed posts</span>
                <span className="strong tnum">{f.active_headcount} / {f.contracted_headcount}</span>
              </div>
              <Meter value={f.active_headcount} max={f.contracted_headcount} tone={short ? "crit" : undefined} />
            </div>
            <div className="bcard-stats">
              <div className="kv-mini"><div className="k">Revenue</div><div className="v">{moneyShort(f.revenue)}</div></div>
              <div className="kv-mini"><div className="k">Margin</div><div className="v">{pct(f.gross_margin_pct)}</div></div>
              <div className="kv-mini"><div className="k">Call-outs</div><div className="v">{pct(f.callout_rate)}</div></div>
            </div>
            <div className="bcard-foot">
              <Badge tone="neutral">{r.pricing === "COST_PLUS" ? "Cost plus" : "Fixed fee"}</Badge>
              <Badge tone={n(f.fill_rate) < 0.8 ? "warn" : "neutral"}>Fill {pct(f.fill_rate, 0)}</Badge>
              {n(f.overtime_hours) > 0 && <Badge tone="neutral">{n(f.overtime_hours)} OT h</Badge>}
              {f.unbilled_coverage_count > 0 && <Badge tone="crit">{money0(f.unbilled_coverage_dollars)} unbilled</Badge>}
            </div>
          </button>
        );
      })}
    </div>
  );
}

function CalloutHeatmap({ rows, absences, go }: { rows: KpiRow[]; absences: Absence[]; go: Nav }) {
  const days = [...new Set(absences.map((a) => a.date).filter(Boolean) as string[])];
  const period = days.length ? days.sort()[0].slice(0, 7) : "";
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
    <Card title="Call-outs across the month" sub="Absences per building and working day; darker means more people out. Click a day to see who and why."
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
                    <button className={`heat-cell h${Math.min(list.length, 3)}`} style={{ width: "100%" }} {...bind(k)}
                      aria-label={`${r.building} ${d}: ${list.length} absent`}
                      onClick={() => list.length === 1 ? go.journey(list[0].id) : list.length > 1 && go.absences({ building: r.building, date: d })}>
                      {list.length > 0 ? list.length : ""}
                    </button>
                    {tip === k && (
                      <span className="tip" role="tooltip">
                        <b>{r.building}</b> · {new Date(`${d}T12:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}<br />
                        {list.length === 0 ? <span className="tip-sub">No call-outs</span> : list.map((a) => <span key={a.id} style={{ display: "block" }}>{a.employee_name} · {a.code} {a.decision !== "written" ? "(held)" : ""}</span>)}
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
  const tones = ["var(--heat-1)", "var(--heat-2)", "var(--heat-3)", "var(--warn)", "var(--crit)"];
  return (
    <Card title="Receivables by age" sub={`${money(total)} open at period end, both legal entities`}>
      <div className="stackbar" style={{ height: 14, marginBottom: 14 }}>
        {ar.map((b, i) => b.open_amount > 0 && <span key={b.bucket} title={`${BUCKET_LABEL[b.bucket]}: ${money(b.open_amount)}`} style={{ width: `${(b.open_amount / total) * 100}%`, background: tones[i] }} />)}
      </div>
      <table className="t">
        <tbody>
          {ar.map((b, i) => (
            <tr key={b.bucket}>
              <td><span className="legend"><span><i style={{ background: tones[i] }} />{BUCKET_LABEL[b.bucket] ?? b.bucket}</span></span></td>
              <td className="r"><button className="figure" onClick={() => onOpen(`Receivables ${BUCKET_LABEL[b.bucket]}: ${money(b.open_amount)}`, b.refs ?? [])}>{money(b.open_amount)}</button></td>
              <td className="r muted small">{total ? pct(b.open_amount / total, 0) : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

export function Overview({ run, onOpen, go }: { run: RunInfo | null; onOpen: OpenRefs; go: Nav & { review: () => void; billing: () => void; quality: () => void } }) {
  const kpis = useLoad(api.kpis);
  const absences = useLoad(api.absences);
  const coverage = useLoad(api.coverage);
  return (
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
        const marginText = sharedLabor && !laborTie ? "Pending allocation" : pct(revenue ? margin / revenue : 0);
        const callouts = sum("callout_shifts"), scheduled = sum("scheduled_shifts");
        const postings = rows.reduce((s, r) => s + (r.refs.fill_rate?.length ?? 0), 0);
        const filled = rows.reduce((s, r) => s + n(r.figures.fill_rate) * (r.refs.fill_rate?.length ?? 0), 0);
        const contracted = sum("contracted_headcount"), active = sum("active_headcount");
        const unbilled = sum("unbilled_coverage_dollars"), unbilledN = sum("unbilled_coverage_count");
        const overdue = d.ar_aging.filter((b) => b.bucket !== "current");
        const overdueAmt = overdue.reduce((s, b) => s + b.open_amount, 0);
        const alerts = buildAlerts(rows, d.ar_aging, run);
        const monthName = run ? new Date(`${run.period}-15T12:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" }) : "";
        const stats: HeroStat[] = [
          { label: "Revenue", value: money0(revenue), sub: `${rows.length} buildings, ${d.clients.length} clients`, title: `Revenue ${money(revenue)}`, refs: refs("revenue") },
          { label: "Gross margin", value: marginText, sub: sharedLabor && !laborTie ? "Shared ledger department" : `${money0(margin)} after ${money0(labor)} labor`, title: "Portfolio gross margin", refs: sharedLabor && laborTie ? [...refs("revenue"), ...laborTie.refs] : refs("gross_margin") },
          { label: "Shifts lost to call-outs", value: String(callouts), sub: `${pct(scheduled ? callouts / scheduled : 0)} of ${scheduled} scheduled`, title: "Call-out shifts", refs: refs("callout_shifts") },
          { label: "Coverage never invoiced", value: money0(unbilled), sub: `${unbilledN} covered shift${unbilledN === 1 ? "" : "s"} on no invoice`, tone: unbilledN > 0 ? "crit" : "good", title: "Unbilled coverage", refs: refs("unbilled_coverage_count") },
          { label: "Staffed posts", value: `${active} / ${contracted}`, sub: active < contracted ? `${contracted - active} short` : "all staffed", tone: active < contracted ? "crit" : "good", title: "Staffed posts", refs: refs("headcount_variance") },
          { label: "Fill rate", value: pct(postings ? filled / postings : 0, 0), sub: `${Math.round(filled)} of ${postings} open shifts`, tone: postings && filled / postings < 0.9 ? "warn" : "good", title: "Dispatch postings", refs: refs("fill_rate") },
          { label: "Overdue receivables", value: money0(overdueAmt), sub: `${pct(overdueAmt / Math.max(1, d.ar_aging.reduce((s, b) => s + b.open_amount, 0)), 0)} of open AR`, tone: overdueAmt > 0 ? "warn" : undefined, title: "Overdue receivables", refs: overdue.flatMap((b) => b.refs ?? []) },
        ];
        const short = contracted - active;
        const headline = `${money0(revenue)} earned. Portfolio margin ${marginText}. ${unbilledN ? `${money0(unbilled)} of coverage was never billed` : "All coverage was billed"}${short > 0 ? `, and ${short} contracted post${short > 1 ? "s are" : " is"} unstaffed.` : "."}`;
        return (
          <div className="stack">
            <Hero month={monthName} headline={headline} stats={stats} onOpen={onOpen} />

            <Loadable state={absences} what="call-outs">{(list) => (
              <Loadable state={coverage} what="coverage">{(cov) => {
                const pick = pickFeatured(list, cov);
                return (
                  <>
                    <Pipeline absences={list} coverage={cov} exceptions={run?.summary.exceptions ?? 0}
                      go={{ absences: () => go.absences({}), billing: go.billing, review: go.review, quality: go.quality }} />
                    <div className="grid-3-1">
                      {pick ? <Featured pick={pick} onJourney={go.journey} /> : <div />}
                      <Attention alerts={alerts} onOpen={onOpen} go={go.review} />
                    </div>
                    <DailyChart absences={list} onDay={(date) => go.absences({ date })} />
                  </>
                );
              }}</Loadable>
            )}</Loadable>

            <MoneyFlow rows={rows} onOpen={onOpen} go={go} />

            <div>
              <div className="section-head"><h2>Buildings</h2><div className="sub">Open a building for its shifts, people and coverage</div></div>
              <BuildingCards rows={rows} go={go} />
            </div>

            <Loadable state={absences} what="call-outs">{(list) => <CalloutHeatmap rows={rows} absences={list} go={go} />}</Loadable>

            <KpiTable rows={rows} onOpen={onOpen} />

            <div className="grid-2">
              <Receivables ar={d.ar_aging} onOpen={onOpen} />
              <Card title="Payroll outcome" sub="Every call-out, coded under Article 14">
                <Loadable state={absences} what="payroll">{(list) => {
                  const codes = new Map<string, number>();
                  list.forEach((a) => a.code && a.decision === "written" && codes.set(a.code, (codes.get(a.code) ?? 0) + 1));
                  const max = Math.max(...codes.values(), 1);
                  const held = list.filter((a) => a.decision !== "written").length;
                  return (
                    <div className="stack" style={{ gap: 8 }}>
                      {[...codes.entries()].sort((a, b) => b[1] - a[1]).map(([c, k]) => (
                        <button key={c} className="money-row" style={{ gridTemplateColumns: "150px 1fr 40px" }} onClick={() => go.absences({})}>
                          <span className="small"><Code code={c} /> <span className="muted">{CODE_LABEL[c] ?? c}</span></span>
                          <span className="stackbar" style={{ height: 10 }}><span className="seg-margin" style={{ width: `${(k / max) * 100}%` }} /></span>
                          <span className="r tnum strong">{k}</span>
                        </button>
                      ))}
                      <div className="small muted" style={{ marginTop: 4 }}>
                        {list.length - held} written to payroll · <span className={held ? "warn strong" : ""}>{held} held for review</span>
                      </div>
                    </div>
                  );
                }}</Loadable>
              </Card>
            </div>
          </div>
        );
      }}
    </Loadable>
  );
}
