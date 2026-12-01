import { useState } from "react";
import { useScreenScope } from "./useScreenScope";
import { DaySummary } from "./api";
import { Icon, shortDate } from "./ui";
import { MetricHelp } from "./MetricInfo";

const shifts = ["DAY", "NIGHT"] as const;
export type Shift = typeof shifts[number];
const shiftName = (shift: string) => shift === "DAY" ? "Day" : "Night";
const gap = (row: DaySummary) => Math.max(0, row.contracted - row.on_post);
const sortShort = (a: DaySummary, b: DaySummary) => gap(b) - gap(a) || a.date.localeCompare(b.date) || a.shift.localeCompare(b.shift);
const weekday = (date: string, options: Intl.DateTimeFormatOptions) => new Date(date + "T12:00:00").toLocaleDateString("en-US", options);
type Props = { days: DaySummary[]; day: string; shift: Shift; pick: (date: string, shift: Shift, inspect?: boolean) => void };

export function initialShift(rows: DaySummary[]) {
  return [...rows].sort(sortShort)[0];
}

function weekStart(date: string) {
  const monday = new Date(date + "T12:00:00Z");
  monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7);
  return monday.toISOString().slice(0, 10);
}

export function ShiftNavigator({ days, day, shift, pick }: Props) {
  const dates = [...new Set(days.map(row => row.date))].sort();
  const index = dates.indexOf(day);
  const selected = days.find(row => row.date === day && row.shift === shift);
  function browse(date: string) {
    const row = days.find(r => r.date === date && r.shift === shift) ?? days.find(r => r.date === date);
    if (row) pick(row.date, row.shift as Shift);
  }
  return <section className="shift-navigator" aria-label="Select a shift roster">
    <div className="shift-date-control">
      <label htmlFor="roster-date">Roster date</label>
      <div><button aria-label="Previous recorded date" disabled={index <= 0} onClick={() => browse(dates[index-1])}>‹</button>
        <select id="roster-date" value={day} onChange={e => browse(e.target.value)}>{dates.map(date =>
          <option key={date} value={date}>{shortDate(date)}</option>)}</select>
        <button aria-label="Next recorded date" disabled={index === dates.length - 1} onClick={() => browse(dates[index+1])}>›</button></div>
    </div>
    <div className="shift-choice"><span>Shift</span><div className="view-switch" role="group" aria-label="Roster shift">
      {shifts.map(s => <button key={s} aria-pressed={shift === s} disabled={!days.some(r => r.date === day && r.shift === s)} onClick={() => pick(day,s)}>
        <Icon name={s === "DAY" ? "sun" : "moon"} size={13}/>{shiftName(s)}</button>)}</div></div>
    {selected && <button className={`shift-position ${gap(selected) ? "below" : ""}`} onClick={() => pick(day,shift,true)} aria-label={`View roster, ${selected.on_post} of ${selected.contracted} contracted on post`}>
      <span>{gap(selected) ? `${gap(selected)} ${gap(selected) === 1 ? "post" : "posts"} short` : selected.on_post > selected.contracted ? "Above contract" : "At contract"}</span>
      <strong>{selected.on_post} / {selected.contracted} <small>on post</small></strong><Icon name="arrow" size={15}/></button>}
  </section>;
}

export function ShiftCoverage({ days, day, shift, pick }: Props) {
  const short = days.filter(row => gap(row) > 0).sort(sortShort);
  const punches = days.filter(row => row.no_punch > 0).sort((a,b) => b.no_punch - a.no_punch || sortShort(a,b));
  const [issue, setIssue] = useState<"short" | "punch">("short");
  const exceptions = issue === "short" ? short : punches;
  const dates = [...new Set(days.map(row => row.date))].sort();
  const weeks = [...new Set(dates.map(weekStart))];
  const currentWeek = weekStart(day);
  useScreenScope("shift_coverage", { filter: issue === "short" ? "Short coverage" : "Missing punches",
    week_start: currentWeek, matching_shifts: exceptions.length });
  const daysInWeek = dates.filter(d => weekStart(d) === currentWeek);
  const rows = new Map(days.map(row => [row.date + row.shift, row]));

  function selectWeek(week: string) {
    const options = days.filter(row => weekStart(row.date) === week).sort((a,b) => a.date.localeCompare(b.date));
    const row = options.find(r => r.shift === shift) ?? options[0];
    if (row) pick(row.date, row.shift as Shift);
  }

  return <aside className="shift-intelligence" aria-label="Shift coverage">
    <header><h2>Shift coverage</h2><select aria-label="Roster week" value={currentWeek} onChange={e => selectWeek(e.target.value)}>
      {weeks.map(w => <option key={w} value={w}>Week of {weekday(w,{month:"short",day:"numeric"})}</option>)}
    </select></header>
    <table className="week-table site-week"><caption>On post / contracted</caption>
      <thead><tr><th scope="col">Shift</th>{daysInWeek.map(date => <th scope="col" key={date}>{weekday(date,{weekday:"short"})}<small>{Number(date.slice(-2))}</small></th>)}</tr></thead>
      <tbody>{shifts.map(s => <tr key={s}><th scope="row">{shiftName(s)}</th>{daysInWeek.map(date => {
        const row = rows.get(date + s);
        return <td key={date}>{row ? <button className={gap(row) ? "week-short" : ""} aria-pressed={day === date && s === shift}
          aria-label={`${shortDate(date)} ${shiftName(s)}, ${row.on_post} of ${row.contracted} on post`}
          onClick={() => pick(date,s,true)}>{row.on_post}/{row.contracted}</button> : <span aria-label="No shift recorded">—</span>}</td>;
      })}</tr>)}</tbody>
    </table>
    <div className="shift-finding"><div><strong>{short.length}</strong><span> / {days.length}</span></div><div><b>shifts below contract</b><MetricHelp label="Shifts below contract" value={short.length + " of " + days.length + " shifts"}
        definition="Count the service-month shifts where the recorded on-post headcount is lower than the contracted posts for that shift. Choose a short shift in the list to inspect its roster."/><p>{weekday(day,{month:"long",year:"numeric"})}</p></div></div>
    <div className="register-tabs shift-issue-tabs" role="group" aria-label="Shift exceptions">
      <button aria-pressed={issue === "short"} onClick={() => setIssue("short")}>Short shifts <b>{short.length}</b></button>
      <button aria-pressed={issue === "punch"} onClick={() => setIssue("punch")}>Missing punches <b>{punches.length}</b></button>
    </div>
    <div className="shift-agenda">
      {exceptions.map(row => {
        const active = row.date === day && row.shift === shift;
        const amount = issue === "short" ? gap(row) : row.no_punch;
        const label = issue === "short" ? (amount === 1 ? "post short" : "posts short") : (amount === 1 ? "missing punch" : "missing punches");
        return <button key={row.date + row.shift} aria-pressed={active} onClick={() => pick(row.date,row.shift as Shift,true)}>
          <span>{shortDate(row.date)}<small>{shiftName(row.shift)} shift</small></span><b>{amount} {label}</b><Icon name="arrow" size={13}/>
        </button>;
      })}
      {!exceptions.length && <p className="empty">{issue === "short" ? "No short shifts in this period." : "No missing punches in this period."}</p>}
    </div>
  </aside>;
}
