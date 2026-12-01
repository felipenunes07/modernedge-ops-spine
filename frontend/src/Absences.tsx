import { useState } from "react";
import { ScreenScope, searchResults } from "./useScreenScope";
import { Absence, api, RunInfo } from "./api";
import { Badge, Card, Code, CODE_LABEL, Icon, OpenRefs, PageHead, Person, SourcesLink, shortDate, Tone } from "./ui";
import { MetricHelp } from "./MetricInfo";
import { Loadable, useLoad } from "./useLoad";
import "./payroll.css";

const START: Record<string, string> = { DAY: "07:00:00", NIGHT: "16:00:00" };
const easternOffset = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", timeZoneName: "shortOffset" });

// The API stores site wall times and measures elapsed notice on the Eastern clock.
function easternInstant(value: string) {
  if (/(Z|[+-]\d{2}:\d{2})$/i.test(value)) return Date.parse(value);
  const wall = Date.parse(value + "Z");
  if (!Number.isFinite(wall)) return NaN;
  const offsetAt = (ms: number) => Number(easternOffset.formatToParts(ms).find(p => p.type === "timeZoneName")?.value.replace("GMT", ""));
  const before = offsetAt(wall - 86400000);
  const after = offsetAt(wall + 86400000);
  const early = wall - before * 3600000;
  if (before === after || offsetAt(early) === before) return early;
  const other = wall - after * 3600000;
  return offsetAt(other) === after ? other : early;
}

export function noticeHours(a: Absence): number | null {
  const start = a.shift && START[a.shift];
  if (!a.received_at || !a.date || !start) return null;
  const hours = (easternInstant(a.date + "T" + start) - easternInstant(a.received_at)) / 3600000;
  return Number.isFinite(hours) ? hours : null;
}

export type AbsenceFilter = { building?: string; date?: string; code?: string };
type PayrollRecord = Pick<Absence, "decision" | "submission_id" | "final_status">;
const STATUS = {
  posted: ["Posted", "good"], pending: ["Processing in payroll", "info"],
  unverified: ["Final status unverified", "neutral"],
  simulated: ["Dry-run", "info"], failed: ["Payroll failure", "crit"],
  held: ["Held for review", "warn"], deciding: ["In review", "warn"],
  rejected: ["Rejected in review", "neutral"], unknown: ["Unverified", "neutral"],
} as const;
type StatusKey = keyof typeof STATUS;
export function payrollOutcome(record: PayrollRecord): { key: StatusKey; label: string; tone: Tone } {
  const status = record.final_status?.trim().toUpperCase();
  let key: StatusKey = "unknown";
  let detail: string | undefined;
  if (record.decision === "held_for_review") key = "held";
  else if (record.decision === "deciding") key = "deciding";
  else if (record.decision === "rejected") key = "rejected";
  else if (record.decision === "written") {
    if (record.submission_id === "DRY-RUN") key = "simulated";
    else if (status === "POSTED") key = "posted";
    else if (["REJECTED", "FAILED", "ERROR", "VOIDED"].includes(status ?? "")) {
      key = "failed";
      detail = status === "REJECTED" ? "Rejected by payroll" : status === "VOIDED" ? "Voided in payroll" : undefined;
    } else if (status === "RECEIVED" || status === "PENDING") {
      key = "pending";
      detail = status === "RECEIVED" ? "Received by payroll" : "Pending in payroll";
    } else if (!status) key = "unverified";
    else detail = "Payroll · " + status;
  } else if (record.decision) detail = record.decision.replaceAll("_", " ");
  return { key, label: detail ?? STATUS[key][0], tone: STATUS[key][1] };
}

export function sourceName(value: string) {
  return value === "reception_log" ? "Reception log" : value === "area_manager_chat" ? "Managers’ chat" : value.replaceAll("_", " ");
}

type Filter = StatusKey | "all" | "review" | "unconfirmed";
const matches = (key: StatusKey, filter: Filter) => filter === "all" || key === filter ||
  (filter === "review" && (key === "held" || key === "deciding")) ||
  (filter === "unconfirmed" && (key === "pending" || key === "unverified"));

export function Absences({ initial, onOpen, onJourney, run }: {
  initial: AbsenceFilter; onOpen: OpenRefs; onJourney: (id: number) => void; run?: RunInfo | null;
}) {
  const state = useLoad(api.absences);
  const [outcome, setOutcome] = useState<Filter>("all");
  const [code, setCode] = useState(initial.code ?? "");
  const [building, setBuilding] = useState(initial.building ?? "");
  const [date, setDate] = useState(initial.date ?? "");
  const [q, setQ] = useState("");

  function reset() { setOutcome("all"); setCode(""); setBuilding(""); setDate(""); setQ(""); }
  return <Loadable state={state} what="payroll decisions">{rows => {
    const entries = rows.map(a => ({ a, status: payrollOutcome(a) }));
    const count = (filter: Filter) => entries.filter(r => matches(r.status.key, filter)).length;
    const matchedWithoutReadback = run?.summary.payroll_mode === "dry-run"
      ? entries.filter(({ a, status }) => status.key === "unverified" && a.submission_id?.trim()).length : 0;
    const buildings = [...new Set(rows.flatMap(r => r.building ? [r.building] : []))].sort();
    const codes = [...new Set(rows.flatMap(r => r.code ? [r.code] : []))].sort();
    const search = q.trim().toLowerCase();
    const shown = entries.filter(({ a, status }) => matches(status.key, outcome) &&
      (!code || a.code === code) && (!building || a.building === building) && (!date || a.date === date) &&
      (!search || [a.employee_name, a.employee_id, a.message, a.building, a.submission_id, a.source_ref, a.reason].some(v => v?.toLowerCase().includes(search))));
    const filters: { key: Filter; label: string; caption: string; definition:string }[] = [
      { key: "review", label: "Awaiting decision", caption: "Held or being reviewed", definition:"Counts absence cases held for review or with a decision in progress." },
      { key: "posted", label: "Posted", caption: "Confirmed by payroll", definition:"Counts written decisions with a final POSTED status from payroll. Each resolved absence counts once." },
      { key: "unconfirmed", label: "Unconfirmed", caption: "Pending or unverified", definition:"Counts cases classified as pending or unverified, including a payroll receipt awaiting a final status." },
      { key: "simulated", label: "Dry-run", caption: "Simulated submissions", definition:"Counts written decisions recorded with a DRY-RUN submission ID." },
      { key: "failed", label: "Payroll failures", caption: "Failed, rejected or voided", definition:"Counts written decisions whose payroll response was FAILED, ERROR, REJECTED or VOIDED." },
    ];
    return <div className="task-page pay-page">
      <ScreenScope section="absences" fields={{ status: outcome, code, building, date,
        ...searchResults(search, shown, "matching_case_ids", ({a}) => String(a.id)) }}/>
      <PageHead title="Absences and payroll" actions={<><a className="btn ghost" href="#/runs/payroll">Payroll write history</a> <a className="btn" href="#/review">Open review queue <Icon name="arrow" size={15}/></a></>}>
        {run ? "Service period " + run.period + " · Last run in " + run.summary.payroll_mode + " mode" : "Absence decisions and payroll receipts"}
        {matchedWithoutReadback > 0 && <span className="cell-detail">
          The dry run matched {matchedWithoutReadback} {matchedWithoutReadback === 1 ? "absence" : "absences"} to existing payroll receipts and skipped final-status readback.
        </span>}
      </PageHead>
      <div className="pay-metrics" aria-label="Payroll outcomes">{filters.map(f => <div className="metric-with-help" key={f.key}><button className="pay-metric-primary" aria-pressed={outcome === f.key} onClick={() => { reset(); setOutcome(outcome === f.key ? "all" : f.key); }}>
        <span className="pay-metric-label"><i className={"pay-dot " + f.key}/>{f.label}</span><strong>{count(f.key)}</strong><small>{f.caption}</small>
      </button><MetricHelp label={f.label} value={count(f.key)} definition={f.definition + " The count covers the full service period before register filters."}
        refs={entries.filter(r=>matches(r.status.key,f.key)).map(({a})=>({source:a.source,ref:a.source_ref}))} onOpen={onOpen}/></div>)}</div>
      <Card flush className="task-register pay-register" title="Absence register" sub={shown.length + " of " + rows.length + " records"}>
        <div className="register-filters pay-filters">
          <input type="search" aria-label="Search absences" placeholder="Search employee, message or receipt" value={q} onChange={e => setQ(e.target.value)}/>
          <select aria-label="Payroll outcome" value={outcome} onChange={e => setOutcome(e.target.value as Filter)}>
            <option value="all">All outcomes</option><option value="review">Awaiting decision ({count("review")})</option>
            <option value="unconfirmed">Unconfirmed ({count("unconfirmed")})</option>
            {(Object.keys(STATUS) as StatusKey[]).filter(k => count(k) || outcome === k).map(k => <option value={k} key={k}>{STATUS[k][0]} ({count(k)})</option>)}
          </select>
          <select aria-label="Building" value={building} onChange={e => setBuilding(e.target.value)}><option value="">All buildings</option>{[...new Set([...buildings, ...(building ? [building] : [])])].map(b => <option key={b} value={b} translate="no">{b}</option>)}</select>
          <select aria-label="Payroll code filter" value={code} onChange={e => setCode(e.target.value)}><option value="">All codes</option>{codes.map(c => <option value={c} key={c}>{c} · {CODE_LABEL[c] ?? c}</option>)}</select>
          <input type="date" aria-label="Absence date" value={date} onChange={e => setDate(e.target.value)}/>
          {(outcome !== "all" || code || building || date || q) && <button className="link small" onClick={reset}>Clear filters</button>}
        </div>
        <div className="table-wrap"><table className="t pay-table" aria-label="Absence register">
          <thead><tr>
            <th scope="col" className="pay-employee-col">Employee / building</th><th scope="col" className="pay-shift-col">Missed shift</th>
            <th scope="col" className="pay-notice-col">Notice</th><th scope="col" className="pay-code-col">Payroll code</th>
            <th scope="col" className="pay-outcome-col">Outcome / receipt</th><th scope="col" className="pay-evidence-col">Evidence</th><th scope="col">Case</th>
          </tr></thead>
          <tbody>{shown.map(({ a, status }) => {
            const h = noticeHours(a);
            return <tr key={a.id}>
              <td className="pay-person"><button className="person-link" onClick={() => onJourney(a.id)}><Person name={a.employee_name} sub={a.building ?? "Unknown building"} /></button></td>
              <td><span className="pay-field-label" aria-hidden="true">Missed shift</span><strong>{shortDate(a.date) || "Date unknown"}</strong><small className="cell-detail">{a.shift ? a.shift.toLowerCase() + " shift" : "Shift unknown"}</small></td>
              <td className="tnum"><span className="pay-field-label" aria-hidden="true">Notice</span>{h === null ? "Unknown" : h < 0 ? "After start" : h.toFixed(1) + " h"}</td>
              <td><span className="pay-field-label" aria-hidden="true">Payroll code</span><Code code={a.code} /><small className="cell-detail">{a.kind?.toLowerCase().replaceAll("_", " ") ?? "Unclassified"}</small></td>
              <td><span className="pay-field-label" aria-hidden="true">Outcome / receipt</span><Badge tone={status.tone}>{status.label}</Badge>
                {a.submission_id && a.submission_id !== "DRY-RUN" && <small className="cell-detail mono">{a.submission_id}</small>}
                {matches(status.key, "review") && a.reason && <details className="pay-hold-reason"><summary>Hold reason</summary><small className="cell-detail">{a.reason}</small></details>}
              </td>
              <td><SourcesLink title={sourceName(a.source) + " · " + a.source_ref} refs={[{ source: a.source, ref: a.source_ref }, { source: a.source + "_extraction", ref: a.source_ref }]} onOpen={onOpen} label={sourceName(a.source)} />
                {a.extraction_confidence != null && <small className="cell-detail">{Math.round(a.extraction_confidence*100)}% model confidence</small>}
              </td>
              <td className="pay-actions">
                {matches(status.key, "review") && <a className="pay-row-action" href={"#/review/" + a.id}>Review case <Icon name="arrow" size={12}/></a>}
                <button className="pay-row-action" onClick={() => onJourney(a.id)}>View journey <Icon name="arrow" size={12}/></button>
              </td>
            </tr>;
          })}
          {!shown.length && <tr><td colSpan={7} className="empty">{rows.length ? "No absences match these filters." : "No absences were recorded for this period."}</td></tr>}</tbody>
        </table></div>
      </Card>
    </div>;
  }}</Loadable>;
}
