import type { ReactNode } from "react";
import { Coverage, Ref, SourceRecord } from "./api";
import { Badge, Code, CODE_LABEL, Drawer, hhmm, money, OpenRefs, PAID, Person, SourcesLink, shortDate } from "./ui";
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

const load = (id: number) => fetch(`/api/absences/${id}/journey`).then(async (r) => {
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<JourneyData>;
});

function Step({ n, title, state = "done", refs, onOpen, children }: { n: number; title: string; state?: "done" | "warn"; refs?: Ref[]; onOpen: OpenRefs; children: ReactNode }) {
  return (
    <li className={`tl-step ${state}`}>
      <span className="tl-dot">{n}</span>
      <div>
        <div className="tl-head"><h3>{title}</h3>{refs && <SourcesLink title={title} refs={refs} onOpen={onOpen} />}</div>
        <div className="tl-body">{children}</div>
      </div>
    </li>
  );
}

const ts = (v: string | null) => (v ? `${shortDate(v)} ${hhmm(v)}` : "unknown");

export function Journey({ id, onClose, onOpen }: { id: number; onClose: () => void; onOpen: OpenRefs }) {
  const state = useLoad(() => load(id), [id]);
  const a = state.data?.absence;
  return (
    <Drawer wide onClose={onClose} head={
      <>
        <div className="eyebrow">One absence, from the message to the money</div>
        {a ? <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 4 }}><Person name={a.employee_name} sub={`${a.building ?? ""} · ${shortDate(a.date)} · ${a.shift?.toLowerCase() ?? ""} shift`} /><Code code={a.code} /></div> : <h2>Loading…</h2>}
      </>
    }>
      <Loadable state={state} what="this absence">
        {(j) => {
          const a = j.absence;
          const ex = (j.extraction?.data ?? {}) as Record<string, unknown>;
          const hours = j.notice.hours;
          const late = hours !== null && hours < j.notice.required;
          const scale = Math.max(24, Math.ceil((hours ?? 0) / 6) * 6);
          const filled = j.coverage.filter((c) => c.status === "FILLED");
          const days = Array.isArray(ex.days) ? (ex.days as { kind: string; weekday: string | null }[]).map((d) => d.weekday ?? d.kind.toLowerCase()).join(", ") : "?";
          return (
            <ol className="timeline">
              <Step n={1} title="The message" onOpen={onOpen} refs={[{ source: a.source, ref: a.source_ref }, ...j.duplicates.filter(Boolean).map((d) => ({ source: d!.source, ref: d!.ref }))]}>
                <div className="small muted">{a.source === "reception_log" ? `Reception log, row ${a.source_ref}` : `Area managers' chat, ${a.source_ref}`} · {String(j.message?.data.channel ?? "")} · from {String(j.message?.data.caller ?? "")}</div>
                <blockquote>{String(j.message?.data.text ?? "")}</blockquote>
                <div className="small">Received <b>{ts(a.received_at)}</b> <span className="muted">({a.received_basis})</span></div>
                {j.duplicates.filter(Boolean).map((d, i) => <div key={i} className="small muted">Also reported in {d!.source.replaceAll("_", " ")} ({d!.ref}); merged, the earliest report counts.</div>)}
              </Step>

              <Step n={2} title="What the model read" onOpen={onOpen} refs={j.extraction ? [{ source: j.extraction.source, ref: j.extraction.ref }] : []}>
                {j.extraction ? (
                  <dl className="facts-grid">
                    <dt>Worker</dt><dd>{String(ex.absent_worker_name ?? "?")}</dd>
                    <dt>Reason</dt><dd>{String(ex.absence_type ?? "?").replaceAll("_", " ").toLowerCase()}</dd>
                    <dt>Days</dt><dd>{days}</dd>
                    <dt>Building, shift</dt><dd>{String(ex.building_text ?? "not stated")}, {String(ex.shift ?? "not stated").toLowerCase()}</dd>
                    {ex.english_summary ? <><dt>In English</dt><dd className="muted">{String(ex.english_summary)}</dd></> : null}
                  </dl>
                ) : <div className="muted small">No model reading stored.</div>}
                <div className="xs muted">The model only extracts facts. The date, the person, the notice and the payroll code are computed by deterministic code.</div>
              </Step>

              <Step n={3} title="Who and when" onOpen={onOpen} refs={a.employee_id ? [{ source: "employee", ref: a.employee_id }] : []} state={j.employee ? "done" : "warn"}>
                {j.employee ? (
                  <dl className="facts-grid">
                    <dt>Employee</dt><dd>{j.employee.name} <span className="muted">({j.employee.id}, payroll {j.employee.payroll_id ?? "none"})</span></dd>
                    <dt>Role</dt><dd>{j.employee.job_class}, {j.employee.union_member && j.employee.employment_type !== "TEMP" ? "bargaining unit" : "not in the bargaining unit"}, hired {j.employee.hire_date ?? "unknown"}</dd>
                    <dt>Shift missed</dt><dd>{a.building} · {shortDate(a.date)} · {a.shift?.toLowerCase()} shift starting {j.notice.shift_start}</dd>
                  </dl>
                ) : <div className="crit small">The worker could not be identified.</div>}
                {a.notes?.length > 0 && <ul className="small muted" style={{ margin: 0, paddingLeft: 18 }}>{a.notes.map((x, i) => <li key={i}>{x}</li>)}</ul>}
              </Step>

              <Step n={4} title="Article 14 decides the code" onOpen={onOpen} state={late ? "warn" : "done"}>
                <div className="small">Notice given <b className={late ? "crit" : "good"}>{hours === null ? "unknown" : hours < 0 ? "after the shift started" : `${hours.toFixed(1)} hours`}</b> before the shift; at least {j.notice.required} hours required (14.2).</div>
                {hours !== null && (
                  <div>
                    <div className="notice-bar">
                      <span className={`fill ${late ? "late" : ""}`} style={{ width: `${Math.max(1, Math.min(100, (Math.max(0, hours) / scale) * 100))}%` }} />
                      <span className="req" style={{ left: `${(j.notice.required / scale) * 100}%` }} title="4 hours required" />
                    </div>
                    <div className="xs muted" style={{ display: "flex", justifyContent: "space-between" }}><span>shift start</span><span>4 h</span><span>{scale} h before</span></div>
                  </div>
                )}
                <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                  <Code code={a.code} big />
                  <div><div className="strong">{a.code ? CODE_LABEL[a.code] : "No code"}{a.code ? (PAID.has(a.code) ? ", paid" : ", unpaid") : ""}</div><div className="small muted">{a.rule}</div></div>
                </div>
              </Step>

              <Step n={5} title="Payroll" onOpen={onOpen} state={a.decision === "written" ? "done" : "warn"}>
                {a.decision === "written" ? (
                  <div className="small"><Badge tone="good" icon="check">written once</Badge> as <Code code={a.code} /> · submission <span className="mono">{a.submission_id}</span> · {a.final_status ? <>payroll reports <b>{a.final_status}</b></> : <span className="muted">status not read back (payroll dry-run)</span>}</div>
                ) : (
                  <div className="small"><Badge tone="warn" icon="clock">held for review</Badge> {a.reason}</div>
                )}
                {j.reviews.map((r, i) => <div key={i} className="small muted">Reviewed {r.at.slice(0, 16).replace("T", " ")}: {r.action} {r.code ?? ""} {r.note ? `(${r.note})` : ""}, {r.result}</div>)}
              </Step>

              <Step n={6} title="Who covered the post" onOpen={onOpen} refs={j.coverage.map((c) => ({ source: "dispatch_posting", ref: c.posting_id }))} state={filled.length ? "done" : "warn"}>
                {j.coverage.length === 0 && <div className="small muted">No dispatch posting for this absence.</div>}
                {j.coverage.map((c) => (
                  <div key={c.posting_id} className="small" style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                    <span className="mono">{c.posting_id}</span>
                    {c.status === "FILLED"
                      ? <><Person name={c.covering_name} sub={`${c.fill_type === "OT" ? "on overtime" : "replacement"} · on site ${hhmm(c.on_site_in) || "?"} to ${hhmm(c.on_site_out) || "?"}`} /></>
                      : <Badge tone="warn" icon="alert">{c.status.toLowerCase()}: the post was not covered</Badge>}
                  </div>
                ))}
              </Step>

              <Step n={7} title="What it cost and what was billed" onOpen={onOpen} refs={j.invoices.map((i) => ({ source: i.source, ref: i.ref }))}
                state={filled.some((c) => c.billable !== null && !c.invoice_ref) ? "warn" : "done"}>
                {filled.length === 0 && <div className="small muted">No coverage cost: the post went unfilled.</div>}
                {filled.map((c) => (
                  <div key={c.posting_id} className="stack" style={{ gap: 8 }}>
                    <div className="money-box">
                      {c.fill_type === "OT" && <div><div className="k">Overtime wages</div><div className="v">{money(Number(c.base_rate) * 8 * 1.5)}</div><div className="xs muted">8 h x {money(Number(c.base_rate))} x 1.5</div></div>}
                      {c.billable !== null
                        ? <div><div className="k">Billable to {j.building?.client}</div><div className="v">{money(c.billable)}</div><div className="xs muted">cost plus {Math.round(Number(j.building?.markup ?? 0) * 100)}%</div></div>
                        : <div><div className="k">Billable</div><div className="v">$0.00</div><div className="xs muted">fixed monthly fee covers it</div></div>}
                      {c.billable !== null && <div><div className="k">Invoice</div><div className="v" style={{ fontSize: 14 }}>{c.invoice_ref ? <span className="good">{c.invoice_ref}</span> : <span className="crit">not invoiced</span>}</div>
                        <div className="xs muted">{c.invoice_ref ? (c.invoiced_amount !== null && Number(c.invoiced_amount) !== Number(c.billable) ? `billed ${money(c.invoiced_amount)}` : "amount matches") : "revenue left on the table"}</div></div>}
                    </div>
                    {c.backup_note && <details><summary className="small link" style={{ cursor: "pointer" }}>Backup note (Template {j.building?.backup_template})</summary><pre className="note" style={{ marginTop: 6 }}>{c.backup_note}</pre></details>}
                  </div>
                ))}
              </Step>
            </ol>
          );
        }}
      </Loadable>
    </Drawer>
  );
}
