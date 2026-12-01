import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { ScreenScope, useScreenScope, searchResults } from "./useScreenScope";
import { api, DaySummary, kpiProof, KpiRow, RosterRow, ShiftView } from "./api";
import { Badge, Card, Code, Icon, money, OpenRefs, pct, Person, SourcesLink, Tone, hhmm, shortDate } from "./ui";
import { InfoMark } from "./MetricInfo";
import "./buildings.css";
import "./executive.css";
import { initialShift, Shift, ShiftCoverage, ShiftNavigator } from "./ShiftCoverage";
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
    ["Gross margin", f.gross_margin_pct === "" || Number(f.revenue) !== 0 ? pct(f.gross_margin_pct) : "No revenue", "gross_margin_pct"],
    ["Unbilled coverage", f.unbilled_coverage_dollars === "" ? "Pending pricing" : money(f.unbilled_coverage_dollars), "unbilled_coverage_dollars"],
    ["Call-out rate", f.scheduled_shifts ? pct(f.callout_rate) : "No shifts", "callout_rate"],
    ["Dispatch fill rate", k.refs.fill_rate?.length ? pct(f.fill_rate) : "No postings", "fill_rate"],
    ["Overtime hours", `${Number(f.overtime_hours)} h`, "overtime_hours"],
    ["Overtime wages", money(f.overtime_dollars), "overtime_dollars"],
  ];
  return <section className="ops-panel"><h2>Monthly figures</h2>
    <div className="ledger-rows">{metrics.map(([label, value, key]) => <button key={key} aria-haspopup="dialog" aria-label={`${k.building}, ${label}, ${value}. View calculation and sources`} onClick={() => onOpen(
      `${k.building} · ${label}`, key === "callout_rate" ? [...(k.refs.callout_shifts ?? []), ...(k.refs.scheduled_shifts ?? [])] : k.refs[key === "gross_margin_pct" ? "gross_margin" : key] ?? [], kpiProof(k, key)
    )}><span>{label}</span><strong>{value}</strong><InfoMark/></button>)}</div>
  </section>;
}

function BuildingDirectory({ rows, current, select, onOpen }: { rows: KpiRow[]; current: string; select: (name: string) => void; onOpen: OpenRefs }) {
  return <section className="ops-panel directory"><h2>Building directory</h2>
    <table><thead><tr><th>Building</th><th>Roster</th><th>Unbilled</th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.building} className={r.building === current ? "selected" : ""}>
        <td><button translate="no" aria-pressed={r.building === current} onClick={() => select(r.building)}>{r.building}</button></td>
        <td><button aria-haspopup="dialog" className={r.figures.headcount_variance < 0 ? "metric-figure deficit" : "metric-figure"} aria-label={`${r.building} staffing records`} onClick={() => onOpen(`${r.building} · staffing`, r.refs.headcount_variance ?? [], kpiProof(r, "headcount_variance"))}>{r.figures.active_headcount} / {r.figures.contracted_headcount}<InfoMark/></button></td>
        <td><button className="metric-figure" aria-haspopup="dialog" aria-label={`${r.building} unbilled coverage records`} onClick={() => onOpen(`${r.building} · unbilled coverage`, r.refs.unbilled_coverage_dollars ?? [], kpiProof(r, "unbilled_coverage_dollars"))}>{r.figures.unbilled_coverage_dollars === "" ? "Pending pricing" : money(r.figures.unbilled_coverage_dollars)}<InfoMark/></button></td>
      </tr>)}</tbody>
    </table>
    <p className="table-note">Roster shows active employees / contracted posts.</p>
  </section>;
}

function Roster({ view, onOpen, journeyFor }: { view: ShiftView; onOpen: OpenRefs; journeyFor: (row: RosterRow) => (() => void) | null }) {
  const [filter, setFilter] = useState<"all" | "exceptions" | "covering">("all");
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<RosterRow | null>(null);
  const exception = (row: RosterRow) => ["absent", "no punch", "unexpected punch"].includes(row.status) || row.role === "open post";
  const groups = { all: view.rows, exceptions: view.rows.filter(exception), covering: view.rows.filter(row => row.role === "covering") };
  const term = query.trim().toLowerCase();
  const shown = groups[filter].filter(row => [row.employee_name, row.employee_id, row.posting_id, row.code, row.why].some(v => v?.toLowerCase().includes(term)) || !term);
  const selected = expanded && shown.includes(expanded) ? expanded : null;
  useScreenScope("roster", { filter, contracted: view.contracted, on_post: view.on_post,
    employee_id: selected?.employee_id, posting_id: selected?.posting_id, status: selected?.status,
    ...searchResults(term, shown, "matching_roster_ids", row => row.employee_id ?? row.posting_id) });
  const shiftLabel = view.shift === "DAY" ? "Day shift" : "Night shift";
  return <Card flush title="Shift roster" className="roster-panel exec-roster people-roster"
    sub={`${shortDate(view.date)} · ${shiftLabel} · ${view.shift === "DAY" ? "07:00–15:00" : "16:00–00:00 next day"}`}>
    <nav className="register-tabs" aria-label="Roster entries">
      {([["all","All entries"], ["exceptions","Attendance exceptions"], ["covering","Covering"]] as const).map(([key, label]) =>
        <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>{label} <b>{groups[key].length}</b></button>)}
    </nav>
    <div className="exec-roster-controls">
      <input type="search" value={query} onChange={e => setQuery(e.target.value)} aria-label="Search shift roster" placeholder="Find a person, code or posting"/>
      <span aria-live="polite">{shown.length} {shown.length === 1 ? "entry" : "entries"}</span>
    </div>
    <div className="table-wrap" role="region" aria-label="Shift roster table" tabIndex={0}>
      <table className="t"><thead><tr><th>Person / post</th><th>Attendance</th><th>Time clock</th><th className="person-evidence-head">Evidence</th></tr></thead>
        <tbody>{shown.map((r, index) => {
          const status = STATUS[r.status] ?? { label: r.status, tone: "neutral" as Tone };
          const nextDay = r.clock_out && r.clock_out.slice(0, 10) !== view.date;
          const journey = r.status === "absent" ? journeyFor(r) : null;
          const open = expanded === r;
          const role = r.role === "assigned" ? "Assigned" : r.role === "covering" ? "Covering" : r.role;
          const records = <div className="exec-row-actions">{journey && <button className="link small" onClick={journey}>Journey <Icon name="arrow" size={12}/></button>}
            <SourcesLink title={`${r.employee_name ?? "Open post"} · ${view.date} · ${shiftLabel}`} refs={r.refs} onOpen={onOpen} label="Sources"/>
          </div>;
          return <Fragment key={`${r.employee_id}|${r.posting_id}|${r.role}|${index}`}>
            <tr className={open ? "person-open" : ""}>
              <td><button className="roster-person" aria-expanded={open} aria-label={`${open ? "Close" : "Inspect"} ${r.employee_name ?? "open post"}`} onClick={() => setExpanded(open ? null : r)}>
                <i aria-hidden="true">›</i><Person name={r.employee_name ?? "Open post"} sub={role}/></button></td>
              <td><Badge tone={status.tone}>{status.label}</Badge>{r.code && <small className="roster-code">{r.code}</small>}</td>
              <td className="tnum nowrap">{r.clock_in || r.clock_out ? <>{hhmm(r.clock_in) || "—"} – {hhmm(r.clock_out) || "—"}{nextDay && <small className="muted"> +1</small>}</> : "—"}</td>
              <td className="person-evidence">{records}</td>
            </tr>
            {open && <tr className="roster-record"><td colSpan={4}>
              <div><dl>
                <div><dt>Assignment</dt><dd>{role}</dd></div>
                {r.employee_id && <div><dt>Employee ID</dt><dd>{r.employee_id}</dd></div>}
                <div><dt>Attendance</dt><dd>{r.why || status.label}</dd></div>
                {r.posting_id && <div><dt>Dispatch posting</dt><dd>{r.posting_id}</dd></div>}
                {r.code && <div><dt>Payroll code</dt><dd><Code code={r.code}/></dd></div>}
              </dl>{records}</div>
            </td></tr>}
          </Fragment>;
        })}
        {!shown.length && <tr><td colSpan={4} className="empty">{view.rows.length ? "No roster entries match these filters." : "No roster entries for this shift."}</td></tr>}
        </tbody>
      </table>
    </div>
  </Card>;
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
  const [daysError, setDaysError] = useState<string | null>(null);
  const [shiftError, setShiftError] = useState<string | null>(null);
  const [daysAttempt, retryDays] = useState(0);
  const [shiftAttempt, retryShift] = useState(0);
  const building = selected ?? kpis.data?.buildings[0]?.building ?? null;

  const validBuilding = Boolean(kpis.data?.buildings.some(b => b.building === building));

  useEffect(() => {
    if (!building || !validBuilding) return;
    let current = true;
    jump.current = false;
    setDaysError(null); setShiftError(null); setDay(""); setView(null); setDays([]); setDaysLoaded("");
    api.days(building).then((d) => {
      if (!current) return;
      setDays(d); setDaysLoaded(building);
      const worst = initialShift(d);
      if (worst) { setDay(worst.date); setShift(worst.shift as "DAY" | "NIGHT"); }
    }, (e) => { if (current) setDaysError(String(e)); });
    return () => { current = false; };
  }, [building, validBuilding, daysAttempt]);
  useEffect(() => {
    if (!building || !day || daysLoaded !== building) return;
    let current = true;
    setView(null); setShiftError(null);
    api.shift(building, day, shift).then(result => { if (current) setView(result); }, e => { if (current) setShiftError(String(e)); });
    return () => { current = false; };
  }, [building, day, shift, daysLoaded, shiftAttempt]);

  useEffect(() => {
    if (jump.current && view?.building === building && view.date === day && view.shift === shift) {
      jump.current = false;
      roster.current?.focus({ preventScroll: true });
      roster.current?.scrollIntoView({ block: "nearest" });
    }
  }, [view, building, day, shift]);

  const shiftAbsences = useMemo(() => (absences.data ?? []).filter(a =>
    view && a.building === view.building && a.date === view.date && a.shift === view.shift
  ), [absences.data, view]);
  const journeyFor = (row: RosterRow) => {
    if (!row.employee_id) return null;
    const matches = shiftAbsences.filter(a => a.employee_id === row.employee_id &&
      row.refs.some(ref => ref.source === a.source && ref.ref === a.source_ref));
    return matches.length === 1 ? () => onJourney(matches[0].id) : null;
  };

  const pickShift = (date: string, next: Shift, inspect?: boolean) => {
    if (inspect && view?.building === building && view.date === date && view.shift === next) {
      roster.current?.focus({ preventScroll: true });
      roster.current?.scrollIntoView({ block: "nearest" });
    } else jump.current = Boolean(inspect);
    setDay(date); setShift(next);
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
        const hasDays = day && daysLoaded === k.building && days.length > 0;
        return (
          <div className="ops-workspace site-operations">
            <ScreenScope section="buildings" fields={{ building: k.building, client: k.client,
              date: hasDays ? day : undefined, shift: hasDays ? shift : undefined }}/>
            <header className="site-header">
              <div><div className="site-client">{k.client}</div><h1 translate="no">{k.building}</h1>
                <p>{k.pricing === "COST_PLUS" ? "Cost-plus agreement" : "Fixed monthly fee"}<span>·</span>
                  <button aria-haspopup="dialog" aria-label={`${k.building}, ${k.figures.contracted_headcount} contracted posts. View calculation and sources`} onClick={() => onOpen(`${k.building} · contracted posts`, k.refs.contracted_headcount ?? [], kpiProof(k, "contracted_headcount"))}>{k.figures.contracted_headcount} contracted posts <InfoMark/></button>
                </p>
              </div>
              {picker}
            </header>
            {daysError && <div className="card load-error" role="alert"><strong>Could not load shift coverage.</strong><span>{daysError}</span><button className="btn ghost sm" onClick={() => retryDays(n => n + 1)}>Retry</button></div>}
            {hasDays ? <>
              <ShiftNavigator days={days} day={day} shift={shift} pick={pickShift}/>
              <div className="people-grid">
                <div className="people-column">
                  {shiftError && <div className="card load-error" role="alert"><strong>Could not load the selected roster.</strong><span>{shiftError}</span><button className="btn ghost sm" onClick={() => retryShift(n => n + 1)}>Retry</button></div>}
                  {!shiftError && (!view || view.date !== day || view.shift !== shift) && <p className="empty" role="status">Loading selected roster…</p>}
                  {view && view.building === k.building && view.date === day && view.shift === shift && <div ref={roster} tabIndex={-1} aria-label="Selected shift roster"><Roster view={view} onOpen={onOpen} journeyFor={journeyFor}/></div>}
                  {absences.error && <div className="card load-error" role="alert"><strong>Could not load linked call-outs.</strong><button className="btn ghost sm" onClick={absences.reload}>Retry</button></div>}
                </div>
                <ShiftCoverage key={k.building} days={days} day={day} shift={shift} pick={pickShift}/>
              </div>
            </> : !daysError && <p className="empty" role="status">{daysLoaded === k.building ? "No shift records in this period." : "Loading shift coverage…"}</p>}
            <div className="site-reference">
              <BuildingLedger k={k} onOpen={onOpen}/>
              <BuildingDirectory rows={d.buildings} current={k.building} select={select} onOpen={onOpen}/>
            </div>
          </div>
        );
      }}
    </Loadable>
  );
}
