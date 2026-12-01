import { useEffect, useMemo, useState } from "react";
import { Absence, api, DaySummary, KpiRow, ShiftView } from "./api";
import { Badge, Card, Code, Icon, Meter, money, money0, OpenRefs, pct, Person, SourcesLink, Tone, hhmm, shortDate } from "./ui";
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

function Header({ k, onOpen }: { k: KpiRow; onOpen: OpenRefs }) {
  const f = k.figures;
  const stat = (label: string, value: string, refKey: keyof KpiRow["refs"], tone?: string) => (
    <button className="figure" style={{ textAlign: "left", margin: 0, padding: "6px 10px" }} onClick={() => onOpen(`${k.building}: ${label} ${value}`, refKey === "callout_shifts" ? [...(k.refs.callout_shifts ?? []), ...(k.refs.scheduled_shifts ?? [])] : k.refs[refKey] ?? [])}>
      <div className="xs muted strong">{label}</div>
      <div className={`strong tnum ${tone ?? ""}`} style={{ fontSize: 18 }}>{value}</div>
    </button>
  );
  return (
    <Card className="building-header">
      <div>
        <div className="building-identity">
          <div className="eyebrow">{k.client}</div>
          <h1>{k.building}</h1>
          <div className="chips" style={{ marginTop: 8 }}>
            <Badge tone="neutral">{k.pricing === "COST_PLUS" ? "Cost plus" : "Fixed monthly fee"}</Badge>
            <button className="post-source" title="View staffing records" onClick={() => onOpen(`${k.building} · staffing`, k.refs.headcount_variance ?? [])}><Badge tone={f.headcount_variance < 0 ? "crit" : "good"} icon={f.headcount_variance < 0 ? "alert" : "check"}>
              {f.active_headcount} of {f.contracted_headcount} posts staffed
            </Badge></button>
          </div>
        </div>
        <div className="building-metrics">
          {stat("Revenue", money0(f.revenue), "revenue")}
          {stat("Labor", money0(f.labor_cost), "labor_cost")}
          {stat("Margin", pct(f.gross_margin_pct), "gross_margin", f.gross_margin_pct !== "" && Number(f.gross_margin_pct) < 0.05 ? "warn" : "")}
          {stat("Call-outs", `${f.callout_shifts} · ${pct(f.callout_rate)}`, "callout_shifts")}
          {stat("Fill rate", pct(f.fill_rate), "fill_rate", Number(f.fill_rate) < 0.8 ? "warn" : "")}
          {stat("OT", `${Number(f.overtime_hours)} h · ${money0(f.overtime_dollars)}`, "overtime_hours")}
          {f.unbilled_coverage_count > 0 && stat("Unbilled", money(f.unbilled_coverage_dollars), "unbilled_coverage_count", "crit")}
        </div>
      </div>
    </Card>
  );
}

function Calendar({ days, day, shift, pick }: { days: DaySummary[]; day: string; shift: string; pick: (d: string, s: string) => void }) {
  const dates = [...new Set(days.map((d) => d.date))];
  const get = (d: string, s: string) => days.find((x) => x.date === d && x.shift === s);
  return (
    <Card title="Coverage by shift" sub="Each cell shows people on post against contracted staffing."
      actions={<select aria-label="Roster date" value={day} onChange={e => pick(e.target.value, shift)}>
        {dates.map(d => <option key={d} value={d}>{shortDate(d)}</option>)}
      </select>}>
      <div className="table-wrap">
        <div className="cal" style={{ gridTemplateColumns: `48px repeat(${dates.length}, minmax(30px, 1fr))`, minWidth: 48 + dates.length * 32 }}>
          <span />
          {dates.map((d) => <span key={d} className="xs muted" style={{ textAlign: "center" }}>{new Date(`${d}T12:00`).toLocaleDateString("en-US", { weekday: "narrow" })}</span>)}
          {(["DAY", "NIGHT"] as const).map((s) => (
            <Row key={s} label={s === "DAY" ? "Day" : "Night"}>
              {dates.map((d) => {
                const c = get(d, s);
                const gap = c ? c.contracted - c.on_post : 0;
                return (
                  <button key={d} aria-label={`${shortDate(d)}, ${s.toLowerCase()} shift, ${c ? `${c.on_post} of ${c.contracted} on post` : "no data"}`} aria-pressed={d === day && s === shift} className={`cal-cell ${gap >= 2 ? "gap" : gap === 1 ? "short" : ""} ${d === day && s === shift ? "on" : ""}`}
                    onClick={() => pick(d, s)} title={c ? `${shortDate(d)} ${s.toLowerCase()}: ${c.on_post} on post of ${c.contracted}; ${c.absent} out; ${c.open_posts} unfilled` : ""}>
                    <span className="d">{Number(d.slice(8))}</span>
                    <span className="v">{c ? `${c.on_post}/${c.contracted}` : "-"}</span>
                  </button>
                );
              })}
            </Row>
          ))}
        </div>
      </div>
    </Card>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <><span className="cal-label">{label}</span>{children}</>;
}

function Roster({ view, onOpen, journeyFor }: { view: ShiftView; onOpen: OpenRefs; journeyFor: (employeeId: string | null) => (() => void) | null }) {
  const onPost = view.on_post ?? 0;
  const contracted = view.contracted ?? 0;
  return (
    <Card flush title={`${shortDate(view.date)} · ${view.shift === "DAY" ? "Day shift 07:00 to 15:00" : "Night shift 16:00 to 00:00"}`}
      sub="Who was assigned, who clocked in and out, who was out and why, and who covered"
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
  const [days, setDays] = useState<DaySummary[]>([]);
  const [day, setDay] = useState("");
  const [shift, setShift] = useState<"DAY" | "NIGHT">("NIGHT");
  const [view, setView] = useState<ShiftView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const building = kpis.data?.buildings.find(b => b.building === selected)?.building ?? kpis.data?.buildings[0]?.building ?? null;

  useEffect(() => {
    if (!building) return;
    let current = true;
    setErr(null); setDay(""); setView(null); setDays([]);
    api.days(building).then((d) => {
      if (!current) return;
      setDays(d);
      // open on the most eventful shift of the month, so the page starts on something worth seeing
      const worst = [...d].sort((a, b) => (b.contracted - b.on_post) - (a.contracted - a.on_post) || b.absent - a.absent)[0];
      if (worst) { setDay(worst.date); setShift(worst.shift as "DAY" | "NIGHT"); }
    }, (e) => { if (current) setErr(String(e)); });
    return () => { current = false; };
  }, [building]);
  useEffect(() => {
    if (!building || !day) return;
    let current = true;
    setView(null); setErr(null);
    api.shift(building, day, shift).then(result => { if (current) setView(result); }, e => { if (current) setErr(String(e)); });
    return () => { current = false; };
  }, [building, day, shift]);

  const absenceIndex = useMemo(() => new Map((absences.data ?? []).filter((a: Absence) => a.employee_id && a.date).map((a) => [`${a.employee_id}|${a.date}`, a.id])), [absences.data]);
  const journeyFor = (emp: string | null) => {
    const id = emp ? absenceIndex.get(`${emp}|${day}`) : undefined;
    return id === undefined ? null : () => onJourney(id);
  };

  return (
    <Loadable state={kpis} what="buildings">
      {(d) => {
        const k = d.buildings.find((b) => b.building === building) ?? d.buildings[0];
        if (!k) return <Card><p className="empty">No buildings in this service period.</p></Card>;
        return (
          <div className="grid-1-3 building-workspace">
            <nav className="rail" aria-label="Buildings"><h2 className="rail-title">Buildings</h2>
              {d.buildings.map((b) => {
                const f = b.figures;
                const bad = f.headcount_variance < 0 || f.unbilled_coverage_count > 0;
                return (
                  <button key={b.building} className={`rail-item ${b.building === k.building ? "on" : ""}`} onClick={() => select(b.building)}>
                    <div className="row"><span className="strong">{b.building}</span>{bad ? <Badge tone="crit" icon="alert">{f.headcount_variance < 0 ? `${f.headcount_variance}` : "!"}</Badge> : <Badge tone="good" icon="check">ok</Badge>}</div>
                    <div className="xs muted">{b.client}</div>
                    <Meter value={f.active_headcount} max={f.contracted_headcount} tone={f.headcount_variance < 0 ? "crit" : undefined} />
                  </button>
                );
              })}
            </nav>
            <div className="stack" style={{ minWidth: 0 }}>
              <Header k={k} onOpen={onOpen} />
              {err && <div className="card load-error"><strong>Could not load this building's shifts.</strong><span className="muted">{err}</span></div>}
              {days.length > 0 && <Calendar days={days} day={day} shift={shift} pick={(dd, s) => { setDay(dd); setShift(s as "DAY" | "NIGHT"); }} />}
              {view && <Roster view={view} onOpen={onOpen} journeyFor={journeyFor} />}
            </div>
          </div>
        );
      }}
    </Loadable>
  );
}
