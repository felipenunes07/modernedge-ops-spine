import { useEffect, useMemo, useRef, useState } from "react";
import { Absence, api, DaySummary, KpiRow, ShiftView } from "./api";
import { Badge, Card, Code, Icon, Meter, money, money0, OpenRefs, pct, Person, SourcesLink, Tone, hhmm, shortDate } from "./ui";
import "./buildings.css";
import { initialShift, ShiftCoverage } from "./ShiftCoverage";
import { Loadable, useLoad } from "./useLoad";

const STATUS: Record<string, { label: string; tone: Tone }> = {
  present: { label: "On post", tone: "good" },
  absent: { label: "Out", tone: "crit" },
  "no punch": { label: "No punch", tone: "warn" },
  replacement: { label: "Covering", tone: "info" },
  overtime: { label: "Covering on OT", tone: "info" },
  expired: { label: "Unfilled", tone: "warn" },
  open: { label: "Open", tone: "warn" },
  "unexpected punch": { label: "Unexpected punch", tone: "crit" },
};

function BuildingLedger({ k, onOpen }: { k: KpiRow; onOpen: OpenRefs }) {
  const f = k.figures;
  const metrics: [string, string, keyof KpiRow["refs"]][] = [
    ["Revenue", money(f.revenue), "revenue"],
    ["Labor cost", money(f.labor_cost), "labor_cost"],
    ["Gross margin", pct(f.gross_margin_pct), "gross_margin"],
    ["Unbilled coverage", money(f.unbilled_coverage_dollars), "unbilled_coverage_dollars"],
    ["Call-out rate", pct(f.callout_rate), "callout_shifts"],
    ["Dispatch fill rate", pct(f.fill_rate), "fill_rate"],
    ["Overtime", `${Number(f.overtime_hours)} h · ${money0(f.overtime_dollars)}`, "overtime_hours"],
  ];
  return <section className="ops-panel"><h2>Monthly figures</h2>
    <div className="ledger-rows">{metrics.map(([label, value, key]) => <button key={key} onClick={() => onOpen(
      `${k.building} · ${label}`, key === "callout_shifts" ? [...(k.refs[key] ?? []), ...(k.refs.scheduled_shifts ?? [])] : k.refs[key] ?? []
    )}><span>{label}</span><strong>{value}</strong><Icon name="link" size={12}/></button>)}</div>
  </section>;
}

function BuildingDirectory({ rows, current, select, onOpen }: { rows: KpiRow[]; current: string; select: (name: string) => void; onOpen: OpenRefs }) {
  return <section className="ops-panel directory"><h2>Building directory</h2>
    <table><thead><tr><th>Building</th><th>Roster</th><th>Unbilled</th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.building} className={r.building === current ? "selected" : ""}>
        <td><button translate="no" aria-pressed={r.building === current} onClick={() => select(r.building)}>{r.building}</button></td>
        <td><button className={r.figures.headcount_variance < 0 ? "deficit" : ""} aria-label={`${r.building} staffing records`} onClick={() => onOpen(`${r.building} · staffing`, r.refs.headcount_variance ?? [])}>{r.figures.active_headcount} / {r.figures.contracted_headcount}</button></td>
        <td><button aria-label={`${r.building} unbilled coverage records`} onClick={() => onOpen(`${r.building} · unbilled coverage`, r.refs.unbilled_coverage_dollars ?? [])}>{money(r.figures.unbilled_coverage_dollars)}</button></td>
      </tr>)}</tbody>
    </table>
    <p className="table-note">Roster shows active employees / contracted posts.</p>
  </section>;
}

function Roster({ view, onOpen, journeyFor }: { view: ShiftView; onOpen: OpenRefs; journeyFor: (employeeId: string | null) => (() => void) | null }) {
  const onPost = view.on_post ?? 0;
  const contracted = view.contracted ?? 0;
  return (
    <Card flush title={`${shortDate(view.date)} · ${view.shift === "DAY" ? "Day shift 07:00 to 15:00" : "Night shift 16:00 to 00:00"}`}
      className="roster-panel" sub="Shift roster"
      actions={
        <div style={{ minWidth: 220 }}>
          <div className="small" style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
            <span className="muted">On post</span><span className="strong tnum">{onPost} of {contracted} contracted</span>
          </div>
          <Meter value={onPost} max={contracted} tone={onPost < contracted - 1 ? "crit" : onPost < contracted ? "warn" : undefined} />
        </div>
      }>
      <div className="table-wrap">
        <table className="t">
          <thead><tr><th>Person</th><th>Status</th><th className="r">In</th><th className="r">Out</th><th>Why</th><th>Code</th><th /></tr></thead>
          <tbody>
            {view.rows.map((r, i) => {
              const s = STATUS[r.status] ?? { label: r.status, tone: "neutral" as Tone };
              const nextDay = r.clock_out && r.clock_out.slice(0, 10) !== view.date;
              const journey = r.status === "absent" ? journeyFor(r.employee_id) : null;
              return (
                <tr key={i} className={journey ? "clickable" : ""} onClick={journey ?? undefined}>
                  <td><Person name={r.employee_name ?? "Nobody"} sub={r.role === "assigned" ? "Assigned" : r.role === "covering" ? "Covering" : r.role} /></td>
                  <td><Badge tone={s.tone}>{s.label}</Badge></td>
                  <td className="r tnum">{hhmm(r.clock_in)}</td>
                  <td className="r tnum">{hhmm(r.clock_out)}{nextDay && <span className="xs muted"> +1</span>}</td>
                  <td className="small">{r.why}</td>
                  <td><Code code={r.code} /></td>
                  <td className="r nowrap">
                    {journey && <button className="link small" onClick={(e) => { e.stopPropagation(); journey(); }}><Icon name="arrow" size={12} />journey</button>}{" "}
                    <SourcesLink title={`${r.employee_name ?? "Open post"} on ${view.date}`} refs={r.refs} onOpen={onOpen} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export function Buildings({ selected, select, onOpen, onJourney }: { selected: string | null; select: (b: string) => void; onOpen: OpenRefs; onJourney: (id: number) => void }) {
  const kpis = useLoad(api.kpis);
  const absences = useLoad(api.absences);
  const roster = useRef<HTMLDivElement>(null);
  const jump = useRef(false);
  const [daysLoaded, setDaysLoaded] = useState("");
  const [days, setDays] = useState<DaySummary[]>([]);
  const [day, setDay] = useState("");
  const [shift, setShift] = useState<"DAY" | "NIGHT">("NIGHT");
  const [view, setView] = useState<ShiftView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const building = selected ?? kpis.data?.buildings[0]?.building ?? null;

  const validBuilding = Boolean(kpis.data?.buildings.some(b => b.building === building));

  useEffect(() => {
    if (!building || !validBuilding) return;
    let current = true;
    jump.current = false;
    setErr(null); setDay(""); setView(null); setDays([]);
    api.days(building).then((d) => {
      if (!current) return;
      setDays(d); setDaysLoaded(building);
      const worst = initialShift(d);
      if (worst) { setDay(worst.date); setShift(worst.shift as "DAY" | "NIGHT"); }
    }, (e) => { if (current) setErr(String(e)); });
    return () => { current = false; };
  }, [building, validBuilding]);
  useEffect(() => {
    if (!building || !day || daysLoaded !== building) return;
    let current = true;
    setView(null); setErr(null);
    api.shift(building, day, shift).then(result => { if (current) setView(result); }, e => { if (current) setErr(String(e)); });
    return () => { current = false; };
  }, [building, day, shift, daysLoaded]);

  useEffect(() => {
    if (jump.current && view?.building === building && view.date === day && view.shift === shift) {
      jump.current = false;
      roster.current?.focus({ preventScroll: true });
      roster.current?.scrollIntoView({ block: "start" });
    }
  }, [view, building, day, shift]);

  const absenceIndex = useMemo(() => new Map((absences.data ?? []).filter((a: Absence) => a.employee_id && a.date).map((a) => [`${a.employee_id}|${a.date}`, a.id])), [absences.data]);
  const journeyFor = (emp: string | null) => {
    const id = emp ? absenceIndex.get(`${emp}|${day}`) : undefined;
    return id === undefined ? null : () => onJourney(id);
  };

  return (
    <Loadable state={kpis} what="buildings">
      {(d) => {
        const k = d.buildings.find(b => b.building === building);
        if (!d.buildings.length) return <Card><p className="empty">No buildings in this service period.</p></Card>;
        const picker = <label className="site-select">Building<select value={k?.building ?? ""} onChange={e => select(e.target.value)}>
          {!k && <option value="" disabled>Select a building</option>}
          {d.buildings.map(b => <option key={b.building} value={b.building} translate="no">{b.building}</option>)}
        </select></label>;
        if (!k) return <Card title="Building not found" sub="Choose a building from this service period.">{picker}</Card>;
        return (
          <div className="ops-workspace">
            <header className="site-header">
              <div><div className="site-client">{k.client}</div><h1 translate="no">{k.building}</h1>
                <p>{k.pricing === "COST_PLUS" ? "Cost-plus agreement" : "Fixed monthly fee"}<span>·</span>
                  <button onClick={() => onOpen(`${k.building} · contracted posts`, k.refs.contracted_headcount ?? [])}>{k.figures.contracted_headcount} contracted posts <Icon name="link" size={12}/></button>
                </p>
              </div>
              {picker}
            </header>
            <div className="operations-grid">
              <div className="ops-column">
                {err && <div className="card load-error" role="alert"><strong>Could not load shift records.</strong><span>{err}</span></div>}
                {day && daysLoaded === k.building && days.length > 0 ? <ShiftCoverage key={k.building} days={days} day={day} shift={shift} pick={(date, s, inspect) => {
                    if (inspect && view?.building === building && view.date === date && view.shift === s) {
                      roster.current?.focus({ preventScroll: true });
                      roster.current?.scrollIntoView({ block: "start" });
                    } else jump.current = Boolean(inspect);
                    setDay(date); setShift(s);
                  }} />
                  : !err && <p className="empty">{daysLoaded === k.building ? "No shift records in this period." : "Loading shift coverage…"}</p>}
                {view && view.building === k.building && view.date === day && view.shift === shift && <div ref={roster} tabIndex={-1} aria-label="Selected shift roster"><Roster view={view} onOpen={onOpen} journeyFor={journeyFor} /></div>}
              </div>
              <div className="ops-column"><BuildingDirectory rows={d.buildings} current={k.building} select={select} onOpen={onOpen}/><BuildingLedger k={k} onOpen={onOpen}/></div>
            </div>
          </div>
        );
      }}
    </Loadable>
  );
}
