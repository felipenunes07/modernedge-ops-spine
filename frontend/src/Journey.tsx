import type { ReactNode } from "react";
import { Coverage, hhmm, money, Ref, SourceRecord } from "./api";
import { Loadable, useLoad } from "./useLoad";

type JourneyData = {
  absence: {
    id: number; source: string; source_ref: string; employee_id: string | null; employee_name: string | null;
    payroll_id: number | null; date: string | null; shift: string | null; building: string | null; kind: string | null;
    code: string | null; rule: string | null; decision: string; submission_id: string | null; final_status: string | null;
    reason: string; confidence: number; received_at: string | null; received_basis: string; notes: string[];
  };
  message: SourceRecord | null;
  duplicates: (SourceRecord | null)[];
  extraction: SourceRecord | null;
  employee: { id: string; name: string; job_class: string; union_member: boolean; employment_type: string; hire_date: string | null; payroll_id: number | null } | null;
  building: { name: string; client: string; pricing: string; markup: number | null; backup_template: string | null; coverage_billable: boolean } | null;
  notice: { hours: number | null; required: number; shift_start: string };
  coverage: Coverage[];
  invoices: SourceRecord[];
  reviews: { action: string; code: string | null; note: string; at: string; result: string }[];
};

export const journeyApi = (id: number) => fetch(`/api/absences/${id}/journey`).then(async (r) => {
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<JourneyData>;
});

function Step({ n, title, children, refs, onOpen }: { n: number; title: string; children: ReactNode; refs?: Ref[]; onOpen: (t: string, r: Ref[]) => void }) {
  return (
    <li className="step">
      <div className="step-n">{n}</div>
      <div className="step-body">
        <div className="step-head">
          <h3>{title}</h3>
          {refs && refs.length > 0 && <button className="link" onClick={() => onOpen(title, refs)}>sources</button>}
        </div>
        {children}
      </div>
    </li>
  );
}

const ts = (v: string | null) => (v ? v.replace("T", " ").slice(0, 16) : "unknown");

export function Journey({ id, onClose, onOpen }: { id: number; onClose: () => void; onOpen: (t: string, r: Ref[]) => void }) {
  const state = useLoad(() => journeyApi(id), [id]);
  return (
    <aside className="panel journey" role="dialog" aria-label="Absence journey">
      <header>
        <div>
          <div className="eyebrow">One absence, end to end</div>
          <h2>{state.data?.absence.employee_name ?? "Absence"} · {state.data?.absence.date ?? ""}</h2>
        </div>
        <button className="ghost" onClick={onClose}>Close</button>
      </header>
      <Loadable state={state} what="this absence">
        {(j) => {
          const a = j.absence;
          const ex = (j.extraction?.data ?? {}) as Record<string, unknown>;
          const late = j.notice.hours !== null && j.notice.hours < j.notice.required;
          return (
            <ol className="steps">
              <Step n={1} title="The message" onOpen={onOpen}
                refs={[{ source: a.source, ref: a.source_ref }, ...j.duplicates.filter(Boolean).map((d) => ({ source: d!.source, ref: d!.ref }))]}>
                <p className="small muted">{a.source === "reception_log" ? `Reception log row ${a.source_ref}` : `Managers' chat, ${a.source_ref}`} · {String(j.message?.data.channel ?? "")} · from {String(j.message?.data.caller ?? "")}</p>
                <blockquote>{String(j.message?.data.text ?? "")}</blockquote>
                <p className="small">Received <strong>{ts(a.received_at)}</strong> ({a.received_basis}).</p>
                {j.duplicates.filter(Boolean).map((d, i) => (
                  <p key={i} className="small muted">Also reported via {d!.source.replaceAll("_", " ")} {d!.ref}: merged, the earliest report counts.</p>
                ))}
              </Step>

              <Step n={2} title="What the model read" onOpen={onOpen} refs={j.extraction ? [{ source: j.extraction.source, ref: j.extraction.ref }] : []}>
                {j.extraction ? (
                  <ul className="facts-list small">
                    <li>Worker: <strong>{String(ex.absent_worker_name ?? "?")}</strong></li>
                    <li>Reason: <strong>{String(ex.absence_type ?? "?").replaceAll("_", " ").toLowerCase()}</strong></li>
                    <li>Days: {Array.isArray(ex.days) ? (ex.days as { kind: string; weekday: string | null }[]).map((d) => d.weekday ?? d.kind.toLowerCase()).join(", ") : "?"}</li>
                    <li>Building and shift: {String(ex.building_text ?? "not stated")}, {String(ex.shift ?? "not stated").toLowerCase()}</li>
                    {ex.english_summary ? <li className="muted">“{String(ex.english_summary)}”</li> : null}
                  </ul>
                ) : <p className="muted small">No model reading stored.</p>}
                <p className="small muted">The model only extracts facts. Dates, identity, notice and the code below are computed by deterministic code.</p>
              </Step>

              <Step n={3} title="Who and when" onOpen={onOpen} refs={a.employee_id ? [{ source: "employee", ref: a.employee_id }] : []}>
                {j.employee ? (
                  <p className="small"><strong>{j.employee.name}</strong> ({j.employee.id}, payroll {j.employee.payroll_id ?? "none"}) · {j.employee.job_class} · {j.employee.union_member && j.employee.employment_type !== "TEMP" ? "bargaining unit" : "not in the bargaining unit"} · hired {j.employee.hire_date ?? "unknown"}</p>
                ) : <p className="bad small">Worker not identified.</p>}
                <p className="small">{a.building ?? "?"} · {a.date ?? "?"} · {a.shift?.toLowerCase() ?? "?"} shift, starts {j.notice.shift_start || "?"}</p>
                {a.notes?.length > 0 && <ul className="small muted">{a.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
              </Step>

              <Step n={4} title="Union rule (Article 14)" onOpen={onOpen}>
                <p className="small">Notice: <strong className={late ? "bad" : "good"}>{j.notice.hours !== null ? `${j.notice.hours.toFixed(1)} h` : "unknown"}</strong> before the shift; {j.notice.required} h required (14.2).</p>
                <p className="rule"><code className="code-big">{a.code ?? "?"}</code> {a.rule}</p>
              </Step>

              <Step n={5} title="Payroll" onOpen={onOpen}>
                {a.decision === "written" ? (
                  <p className="small"><span className="status s-present">written</span> as <code>{a.code}</code> · submission <code>{a.submission_id}</code> · {a.final_status ? <>payroll reports <strong>{a.final_status}</strong></> : <span className="muted">status not read back (payroll dry-run)</span>}</p>
                ) : (
                  <p className="small"><span className="status s-absent">{a.decision.replaceAll("_", " ")}</span> {a.reason}</p>
                )}
                {j.reviews.map((r, i) => <p key={i} className="small muted">Review {r.at.slice(0, 16)}: {r.action} {r.code ?? ""} {r.note ? `(${r.note})` : ""}, {r.result}</p>)}
              </Step>

              <Step n={6} title="Coverage" onOpen={onOpen} refs={j.coverage.map((c) => ({ source: "dispatch_posting", ref: c.posting_id }))}>
                {j.coverage.length === 0 && <p className="small muted">No dispatch posting for this absence.</p>}
                {j.coverage.map((c) => (
                  <p key={c.posting_id} className="small">
                    <code>{c.posting_id}</code>{" "}
                    {c.status === "FILLED"
                      ? <>covered by <strong>{c.covering_name}</strong> ({c.fill_type === "OT" ? "overtime" : "replacement"}), on site {hhmm(c.on_site_in) || "?"} to {hhmm(c.on_site_out) || "?"}</>
                      : <span className="warn-text">{c.status.toLowerCase()}: the post was not covered</span>}
                  </p>
                ))}
              </Step>

              <Step n={7} title="Money" onOpen={onOpen} refs={j.invoices.map((i) => ({ source: i.source, ref: i.ref }))}>
                {j.coverage.filter((c) => c.status === "FILLED").map((c) => (
                  <div key={c.posting_id} className="small">
                    {c.fill_type === "OT" && <p>Overtime wages: <strong>{money(Number(c.base_rate) * 8 * 1.5)}</strong> (8 h x {money(Number(c.base_rate))} x 1.5)</p>}
                    {j.building && !j.building.coverage_billable && <p>{j.building.client} pays a fixed monthly fee: coverage is included, not billed.</p>}
                    {c.billable !== null && (
                      <p>Billable to {j.building?.client}: <strong>{money(c.billable)}</strong> (cost plus {Math.round(Number(j.building?.markup ?? 0) * 100)}%) ·{" "}
                        {c.invoice_ref ? <span className="good">on invoice {c.invoice_ref}{c.invoiced_amount !== null && c.invoiced_amount !== c.billable ? `, billed ${money(c.invoiced_amount)}` : ""}</span>
                          : <span className="bad">not on any invoice: unbilled</span>}
                      </p>
                    )}
                    {c.backup_note && <details><summary className="small">Backup note (Template {j.building?.backup_template})</summary><pre className="json">{c.backup_note}</pre></details>}
                  </div>
                ))}
                {j.coverage.every((c) => c.status !== "FILLED") && <p className="small muted">No coverage cost: the post went unfilled.</p>}
              </Step>
            </ol>
          );
        }}
      </Loadable>
    </aside>
  );
}
