import type { ReactNode } from "react";
import { useScreenScope, caseSelection } from "./useScreenScope";
import { useState } from "react";
import { Absence, Coverage, Ref, SourceRecord } from "./api";
import { payrollOutcome, sourceName } from "./Absences";
import { OvertimeWages } from "./FinancialExplanation";
import { Badge, Code, CODE_LABEL, Drawer, hhmm, money, OpenRefs, Person, SourcesLink, shortDate } from "./ui";
import { Loadable, useLoad } from "./useLoad";

type ReviewAction = NonNullable<Absence["actions"]>[number] & { employee_id?: string | null; submission_id?: string | null };
export type JourneyData = {
  absence: Absence;
  message: SourceRecord | null;
  duplicates: (SourceRecord | null)[];
  extraction: SourceRecord | null;
  employee: { id: string; name: string; job_class: string; union_member: boolean; employment_type: string; hire_date: string | null; payroll_id: number | null; payroll_status?: string | null } | null;
  building: { name: string; client: string; pricing: string; markup: number | null; backup_template: string | null; coverage_billable: boolean } | null;
  notice: { hours: number | null; required: number; shift_start: string | null };
  coverage: Coverage[];
  invoices: SourceRecord[];
  reviews: ReviewAction[];
  payroll_log?: { at: string; data: Record<string, unknown> }[];
};

export async function loadJourney(id: number): Promise<JourneyData> {
  const r = await fetch("/api/absences/" + id + "/journey");
  if (!r.ok) throw new Error(r.status + " " + await r.text());
  return r.json();
}

export const stamp = (v: string | null) => v ? shortDate(v) + " " + hhmm(v) : "Time unknown";
function NoticePreview({entry}:{entry:Absence}) {
  const [which,setWhich]=useState<"late"|"on_time">("on_time");
  const choices=entry.notice_scenarios;
  if (!choices) return null;
  const selected=choices[which];
  return <details className="pay-disclosure"><summary>Test the notice threshold</summary>
    <p>Hold earlier settled absences and eligibility constant. Change only the notice time for this shift.</p>
    <label>Simulated notice <select aria-label="Simulated notice" value={which} onChange={e=>setWhich(e.target.value as typeof which)}>
      <option value="on_time">4 hours before start</option><option value="late">3 hours 59 minutes before start</option>
    </select></label><p aria-live="polite">{stamp(selected.received_at)} · <Code code={selected.code}/> {selected.rule}</p>
    <small>{selected.reason || "Preview only. Any payroll review holds still apply."}</small></details>;
}
export function confidence(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 1) return "Unknown";
  return Math.round(value * 100) + "%";
}

export function ExtractionFacts({ record }: { record: SourceRecord | null }) {
  if (!record) return <p className="small muted">No extraction was stored for this message.</p>;
  const e = record.data;
  const days = Array.isArray(e.days) ? e.days.flatMap(day => day && typeof day === "object" ? [day.words || day.date || day.weekday || day.kind].filter(Boolean) : []).join(", ") : "";
  return <dl className="pay-facts">
    <dt>Worker as reported</dt><dd>{String(e.absent_worker_name ?? "Unstated")}</dd>
    <dt>Absence type</dt><dd>{String(e.absence_type ?? "Unstated").replaceAll("_", " ").toLowerCase()}</dd>
    <dt>Place / shift</dt><dd>{[e.building_text, e.shift].filter(Boolean).join(" · ") || "Unstated"}</dd>
    <dt>Day as reported</dt><dd>{days || "Unstated"}</dd>
    <dt>Extraction confidence</dt><dd>{confidence(e.confidence)}</dd>
    {e.english_summary ? <><dt>English summary</dt><dd>{String(e.english_summary)}</dd></> : null}
  </dl>;
}

export function PayrollHistory({ journey }: { journey: JourneyData }) {
  // The endpoint groups review actions by message and date. One message can concern multiple workers.
  const reviews = journey.reviews.filter(r => r.employee_id === undefined || (r.employee_id || null) === (journey.absence.employee_id || null));
  const audit = journey.payroll_log ?? [];
  return <div className="pay-history">
    {reviews.length > 0 && <div><h4>Review decisions</h4><ol>{[...reviews].reverse().map((r, i) =>
      <li key={i}><span>{stamp(r.at)}</span><div><strong>{r.action === "approve" ? "Approval" : r.action === "reject" ? "Rejection" : r.action}{r.code && " · " + r.code}</strong><small>{r.result}{r.submission_id ? " · " + r.submission_id : ""}</small>{r.note && <p>{r.note}</p>}</div></li>
    )}</ol></div>}
    {audit.length > 0 && <div><h4>Payroll activity</h4><ol>{audit.map(({ at, data }, i) => {
      const body = typeof data.body === "object" && data.body !== null ? data.body as Record<string, unknown> : {};
      const fields = [data.submission_id, data.status && "Status " + data.status, body.code ?? data.code, data.attempt && "Attempt " + data.attempt, data.reason].filter(Boolean).join(" · ");
      return <li key={i}><span>{stamp(at)}</span><div><strong>{String(data.action ?? "Payroll event").replaceAll("_", " ")}</strong>{fields && <small>{fields}</small>}</div></li>;
    })}</ol></div>}
    {!reviews.length && !audit.length && <p className="small muted">No earlier decisions or payroll activity were linked to this case.</p>}
  </div>;
}

function Step({ n, title, warn, refs, onOpen, children }: { n: number; title: string; warn?: boolean; refs?: Ref[]; onOpen: OpenRefs; children: ReactNode }) {
  return <li className={"tl-step " + (warn ? "warn" : "done")}>
    <span className="tl-dot">{n}</span><div><div className="tl-head"><h3>{title}</h3>{refs && <SourcesLink title={title} refs={refs} onOpen={onOpen}/>}</div><div className="tl-body">{children}</div></div>
  </li>;
}

export function Journey({ id, onClose, onOpen }: { id: number; onClose: () => void; onOpen: OpenRefs }) {
  const state = useLoad(() => loadJourney(id), [id]);
  const a = state.data?.absence;
  useScreenScope("journey", { ...caseSelection(a?.id === id ? a : undefined), case_id: id, tab: "Full history",
    status: a?.id === id ? payrollOutcome(a).label : undefined });
  return <Drawer wide onClose={onClose} head={<>
    <div className="eyebrow">Absence journey · Case {id}</div>
    {a ? <Person name={a.employee_name} sub={[a.building, shortDate(a.date), a.shift].filter(Boolean).join(" · ")}/> : <h2>Absence details</h2>}
  </>}>
    <Loadable state={state} what="this absence">{j => {
      const a = j.absence;
      const outcome = payrollOutcome(a);
      const hours = j.notice.hours;
      const duplicates = j.duplicates.filter((m): m is SourceRecord => m !== null);
      const filled = j.coverage.filter(c => c.status === "FILLED");
      const receipt = a.submission_id && a.submission_id !== "DRY-RUN" ? a.submission_id : null;
      return <ol className="timeline pay-timeline">
        <Step n={1} title="Source message" onOpen={onOpen} refs={[{ source: a.source, ref: a.source_ref }, ...duplicates.map(d => ({ source: d.source, ref: d.ref }))]}>
          <div className="small muted">{[sourceName(a.source) + " · " + a.source_ref, j.message?.data.channel, j.message?.data.caller].filter(Boolean).join(" · ")}</div>
          <blockquote>{String(j.message?.data.text ?? a.message ?? "Message unavailable")}</blockquote>
          <div className="small">Received <b>{stamp(a.received_at)}</b>{a.received_basis && <span className="muted"> · {a.received_basis}</span>}</div>
          {duplicates.map(d => <div key={d.source + d.ref} className="small muted">Merged report · {sourceName(d.source)} · {d.ref}</div>)}
        </Step>
        <Step n={2} title="Model extraction" onOpen={onOpen} refs={j.extraction ? [{ source: j.extraction.source, ref: j.extraction.ref }] : []}><ExtractionFacts record={j.extraction}/></Step>
        <Step n={3} title="Resolved identity and shift" onOpen={onOpen} refs={a.employee_id ? [{ source: "employee", ref: a.employee_id }] : []} warn={!j.employee}>
          {j.employee ? <dl className="pay-facts">
            <dt>Employee</dt><dd>{j.employee.name} · {j.employee.id}</dd>
            <dt>Payroll identity</dt><dd>{j.employee.payroll_id ?? "Unresolved"}{j.employee.payroll_status && " · " + j.employee.payroll_status}</dd>
            <dt>Eligibility</dt><dd>{j.employee.job_class} · {j.employee.union_member && j.employee.employment_type !== "TEMP" ? "Bargaining unit" : "Outside bargaining unit"} · Hired {j.employee.hire_date ?? "date unknown"}</dd>
          </dl> : <div className="warn small">Employee identity remains unresolved.</div>}
          <div className="small">{[a.building ?? "Building unknown", shortDate(a.date) || "Date unknown", a.shift && a.shift.toLowerCase() + " shift", j.notice.shift_start].filter(Boolean).join(" · ")}</div>
          {a.notes?.length > 0 && <ul className="pay-notes">{a.notes.map((note, i) => <li key={i}>{note}</li>)}</ul>}
        </Step>
        <Step n={4} title="Notice and coding rule" onOpen={onOpen} warn={!a.code}>
          <div className="small">Notice given · <b>{hours === null ? "Unknown" : hours < 0 ? Math.abs(hours).toFixed(1) + " h after shift start" : hours.toFixed(1) + " h before shift start"}</b></div>
          <div className="small"><Code code={a.code}/> {a.code ? CODE_LABEL[a.code] ?? a.code : "No code proposed"}</div><p className="small muted">{a.rule || "No coding rule was recorded."}</p>
          <NoticePreview entry={a}/>
        </Step>
        <Step n={5} title="Payroll outcome" onOpen={onOpen} warn={outcome.key !== "posted" && outcome.key !== "simulated"}>
          <div><Badge tone={outcome.tone}>{outcome.label}</Badge>{receipt && <span className="small mono"> · {receipt}</span>}</div>
          {a.reason && <p className="small">{a.reason}</p>}
          <details className="pay-disclosure"><summary>Previous decisions and submission activity</summary><PayrollHistory journey={j}/></details>
        </Step>
        <Step n={6} title="Coverage" onOpen={onOpen} refs={j.coverage.map(c => ({ source: "dispatch_posting", ref: c.posting_id }))} warn={j.coverage.some(c => c.status !== "FILLED")}>
          {!j.coverage.length && <div className="small muted">No dispatch posting is linked to this absence.</div>}
          {j.coverage.map(c => <div className="pay-cover" key={c.posting_id}><span className="mono small">{c.posting_id}</span>
            {c.status === "FILLED" ? <Person name={c.covering_name} sub={[c.fill_type || "Fill type unknown", c.on_site_in && "In " + hhmm(c.on_site_in), c.on_site_out && "Out " + hhmm(c.on_site_out)].filter(Boolean).join(" · ")}/> : <Badge tone="warn">{c.status}</Badge>}
          </div>)}
        </Step>
        <Step n={7} title="Coverage cost and billing" onOpen={onOpen} refs={j.invoices.map(i => ({ source: i.source, ref: i.ref }))} warn={filled.some(c => c.billable !== null && !c.invoice_ref)}>
          {!filled.length && <div className="small muted">No filled posting is linked to this absence.</div>}
          {filled.map(c => <div key={c.posting_id}>
            <div className="money-box">
              {c.fill_type === "OT" && <OvertimeWages row={c}/>}
              <div><div className="k">Billable coverage</div><div className="v">{c.billable != null ? money(c.billable) : j.building?.coverage_billable === false ? "Included" : "Unpriced"}</div>{j.building?.client && <small>{j.building.client}</small>}</div>
              {(c.billable != null || c.invoice_ref) && <div><div className="k">Invoice</div><div className="v small">{c.invoice_ref || "Unbilled"}</div>{c.invoiced_amount != null && <small>{money(c.invoiced_amount)} invoiced</small>}</div>}
            </div>
            {c.backup_note && <details className="pay-disclosure"><summary>Backup note{j.building?.backup_template && " · Template " + j.building.backup_template}</summary><pre className="note">{c.backup_note}</pre></details>}
          </div>)}
        </Step>
      </ol>;
    }}</Loadable>
  </Drawer>;
}
