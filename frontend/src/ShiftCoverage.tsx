import { useState } from "react";
import { DaySummary } from "./api";
import { Icon, shortDate } from "./ui";

const shifts = ["DAY", "NIGHT"] as const;
type Shift = typeof shifts[number];
const shiftName = (shift: string) => shift === "DAY" ? "Day" : "Night";
const gap = (row: DaySummary) => Math.max(0, row.contracted - row.on_post);
const sortShort = (a: DaySummary, b: DaySummary) => gap(b) - gap(a) || a.date.localeCompare(b.date) || a.shift.localeCompare(b.shift);

export function initialShift(rows: DaySummary[]) {
  return [...rows].sort(sortShort)[0];
}

function weekStart(date: string) {
  const monday = new Date(date + "T12:00:00Z");
  monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7);
  return monday.toISOString().slice(0, 10);
}

export function ShiftCoverage({ days, day, shift, pick }: {
  days: DaySummary[]; day: string; shift: string; pick: (date: string, shift: Shift, inspect?: boolean) => void;
}) {
  const short = days.filter(r => gap(r) > 0).sort(sortShort);
  const [mode, setMode] = useState<"short" | "week">(short.length ? "short" : "week");
  const dates = [...new Set(days.map(row => row.date))].sort();
  const weeks = [...new Set(dates.map(weekStart))];
  const week = weekStart(day);
  const visible = dates.filter(date => weekStart(date) === week);
  const weekday = (date: string, options: Intl.DateTimeFormatOptions) => new Date(date + "T12:00:00").toLocaleDateString("en-US", options);
  const nightGaps = short.filter(r => r.shift === "NIGHT").length;
  const rows = new Map(days.map(row => [row.date + row.shift, row]));
  const narrative = !short.length ? "Every recorded shift met its contracted staffing."
    : nightGaps === short.length ? "Every short shift was at night."
    : nightGaps === 0 ? "Every short shift was during the day."
    : `${nightGaps} at night and ${short.length - nightGaps} during the day.`;
  const changeWeek = (start: string) => {
    const choices = days.filter(row => weekStart(row.date) === start).sort((a, b) => a.date.localeCompare(b.date));
    const next = choices.find(row => row.shift === shift) ?? choices[0];
    if (next) pick(next.date, next.shift as Shift);
  };
  return <section className="shift-study">
    <header><h2>Shift coverage</h2><span className="study-period">{weekday(day, { month:"long", year:"numeric" })}</span></header>
    <div className="shift-finding">
      <div><strong>{short.length}</strong><span> / {days.length}</span></div>
      <div><b>shifts below contract</b><p>{narrative}</p></div>
    </div>
    <div className="coverage-pattern" role="img" aria-label={shifts.map(s => `${shiftName(s)}: ${short.filter(r => r.shift === s).length} short shifts`).join(". ")}>
      {shifts.map(s => <div className="pattern-row" key={s}><span>{shiftName(s)}</span>
        <div className="pattern-marks">{dates.map(date => {
          const row = rows.get(date + s);
          return <i key={date} className={!row ? "unknown" : gap(row) ? "under" : ""} title={row ? `${shortDate(date)} · ${row.on_post} of ${row.contracted} on post` : "No shift recorded"}/>;
        })}</div>
        <small>{short.filter(r => r.shift === s).length} short</small>
      </div>)}
      <div className="pattern-axis"><span>{weekday(dates[0], {month:"short",day:"numeric"})}</span><span>{weekday(dates[dates.length-1], {month:"short",day:"numeric"})}</span></div>
    </div>
    <div className="study-controls"><div className="view-switch" aria-label="Coverage view" role="group">
      <button aria-pressed={mode === "short"} onClick={() => {
        setMode("short");
        if (short.length && !short.some(row => row.date === day && row.shift === shift)) pick(short[0].date, short[0].shift as Shift);
      }}>Short shifts <span>{short.length}</span></button>
      <button aria-pressed={mode === "week"} onClick={() => setMode("week")}>Week view</button>
    </div>
    {mode === "week" && <select aria-label="Roster week" value={week} onChange={e => changeWeek(e.target.value)}>
      {weeks.map(w => <option key={w} value={w}>Week of {weekday(w,{month:"short",day:"numeric"})}</option>)}
    </select>}</div>
    {mode === "short" ? !short.length ? <p className="empty">No short shifts in this period.</p> :
      <div className="gap-scroll"><table className="gap-table"><thead><tr><th>Date / shift</th><th>On post</th><th>Shortfall</th><th aria-label="Roster"/></tr></thead>
        <tbody>{short.map(row => {
          const active = row.date === day && row.shift === shift;
          return <tr key={row.date + row.shift} className={active ? "selected" : ""}>
            <td><button aria-pressed={active} onClick={() => pick(row.date, row.shift as Shift)}>{shortDate(row.date)}<small>{shiftName(row.shift)} shift</small></button></td>
            <td>{row.on_post} <span>/ {row.contracted}</span></td>
            <td className="deficit">{gap(row)} {gap(row) === 1 ? "post" : "posts"}</td>
            <td><button className="roster-arrow" aria-label={`View roster for ${shortDate(row.date)} ${shiftName(row.shift)}`} onClick={() => pick(row.date, row.shift as Shift, true)}><Icon name="arrow" size={14}/></button></td>
          </tr>;
        })}</tbody></table></div> :
      <table className="week-table"><thead><tr><th>Shift</th>{visible.map(d => <th key={d}>{weekday(d,{weekday:"short"})}<small>{Number(d.slice(-2))}</small></th>)}</tr></thead>
        <tbody>{shifts.map(s => <tr key={s}><th>{shiftName(s)}</th>{visible.map(d => {
          const row = rows.get(d + s);
          return <td key={d}>{row ? <button aria-label={`${shortDate(d)} ${shiftName(s)}, ${row.on_post} of ${row.contracted} on post`} aria-pressed={d === day && s === shift} onClick={() => pick(d,s)} className={gap(row) ? "week-short" : ""}>{row.on_post}/{row.contracted}</button> : "—"}</td>;
        })}</tr>)}</tbody>
      </table>}
  </section>;
}
