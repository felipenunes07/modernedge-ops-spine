import { useEffect, useMemo, useState } from "react";
import { api, DaySummary, hhmm, Ref, ShiftView } from "./api";

const STATUS_LABEL: Record<string, string> = {
  present: "In",
  absent: "Out",
  "no punch": "No punch",
  replacement: "Covering",
  overtime: "Covering (OT)",
  expired: "Unfilled",
  open: "Open",
  "unexpected punch": "Unexpected punch",
};

export function BuildingView({ onOpen, onJourney }: { onOpen: (title: string, refs: Ref[]) => void; onJourney: (id: number) => void }) {
  const [loadError, setLoadError] = useState<string | null>(null);
  const [absenceIds, setAbsenceIds] = useState<Record<string, number>>({});
  const [buildings, setBuildings] = useState<{ name: string }[]>([]);
  const [building, setBuilding] = useState<string>("");
  const [days, setDays] = useState<DaySummary[]>([]);
  const [day, setDay] = useState<string>("");
  const [shift, setShift] = useState<"DAY" | "NIGHT">("NIGHT");
  const [view, setView] = useState<ShiftView | null>(null);

  useEffect(() => {
    api.buildings().then((b) => { setBuildings(b); if (b[0]) setBuilding(b[0].name); }, (e) => setLoadError(String(e)));
    api.absences().then((rows) => setAbsenceIds(Object.fromEntries(rows.filter((a) => a.employee_id && a.date).map((a) => [`${a.employee_id}|${a.date}`, a.id]))), () => {});
  }, []);
  useEffect(() => {
    if (!building) return;
    api.days(building).then((d) => {
      setDays(d);
      if (!d.some((x) => x.date === day)) setDay(d.length ? d[d.length - 1].date : "");
    });
  }, [building]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (building && day) api.shift(building, day, shift).then(setView);
  }, [building, day, shift]);

  const dates = useMemo(() => [...new Set(days.map((d) => d.date))], [days]);
  const cell = (d: string, s: string) => days.find((x) => x.date === d && x.shift === s);

  if (loadError) return <div className="card load-error" role="alert"><strong>Could not load the buildings.</strong> <span className="muted">{loadError}</span></div>;
  if (!buildings.length) return <p className="muted">Loading buildings…</p>;
  return (
    <div className="stack">
      <section className="card">
        <div className="card-head">
          <h2>Building view</h2>
          <div className="controls">
            <select value={building} onChange={(e) => setBuilding(e.target.value)} aria-label="Building">
              {buildings.map((b) => <option key={b.name}>{b.name}</option>)}
            </select>
            <div className="seg" role="group" aria-label="Shift">
              {(["DAY", "NIGHT"] as const).map((s) => (
                <button key={s} className={shift === s ? "on" : ""} onClick={() => setShift(s)}>{s === "DAY" ? "Day 07:00" : "Night 16:00"}</button>
              ))}
            </div>
          </div>
        </div>
        <p className="muted small">Each square is one shift: people on post against contracted posts. Pick a day to see who was assigned, who punched in, who was out and why, and who covered.</p>
        <div className="calendar">
          {dates.map((d) => {
            const c = cell(d, shift);
            const short = c ? c.on_post < c.contracted : false;
            return (
              <button key={d} className={`day ${d === day ? "on" : ""} ${short ? "short" : ""}`} onClick={() => setDay(d)}
                title={c ? `${c.on_post} on post of ${c.contracted}; ${c.absent} out; ${c.open_posts} unfilled` : ""}>
                <span className="small">{d.slice(5)}</span>
                <strong>{c ? `${c.on_post}/${c.contracted}` : "-"}</strong>
              </button>
            );
          })}
        </div>
      </section>

      {view && (
        <section className="card">
          <div className="card-head">
            <h2>{view.building} · {view.date} · {view.shift === "DAY" ? "Day" : "Night"}</h2>
            <button className={`pill ${view.on_post !== undefined && view.contracted !== null && view.on_post < view.contracted ? "warn" : "ok"}`}
              onClick={() => onOpen(`${view.building} ${view.date} ${view.shift.toLowerCase()}: on post and contracted`,
                [{ source: "contract", ref: view.building }, ...view.rows.filter((r) => ["present", "replacement", "overtime"].includes(r.status)).flatMap((r) => r.refs)])}>
              {view.on_post ?? 0} on post of {view.contracted ?? "?"} contracted
            </button>
          </div>
          <table className="grid">
            <thead>
              <tr><th>Person</th><th>Role</th><th>Status</th><th>In</th><th>Out</th><th>Why</th><th>Code</th><th /></tr>
            </thead>
            <tbody>
              {view.rows.map((r, i) => (
                <tr key={i} className={`row-${r.status.replace(" ", "-")}`}>
                  <td>{r.employee_name ?? <span className="muted">nobody</span>}</td>
                  <td className="muted">{r.role}</td>
                  <td><span className={`status s-${r.status.replace(" ", "-")}`}>{STATUS_LABEL[r.status] ?? r.status}</span></td>
                  <td className="num">{hhmm(r.clock_in)}</td>
                  <td className="num">{hhmm(r.clock_out)}{r.clock_out && r.clock_out.slice(0, 10) !== view.date ? <span className="muted small"> +1</span> : null}</td>
                  <td>{r.why}</td>
                  <td><code>{r.code}</code></td>
                  <td className="nowrap">
                    {r.status === "absent" && absenceIds[`${r.employee_id}|${view.date}`] !== undefined &&
                      <><button className="link" onClick={() => onJourney(absenceIds[`${r.employee_id}|${view.date}`])}>journey</button>{" "}</>}
                    <button className="link" onClick={() => onOpen(`${r.employee_name ?? "Open post"} on ${view.date}`, r.refs)}>sources</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
