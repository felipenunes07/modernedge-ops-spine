import { useEffect, useRef, useState } from "react";
import { ScreenScope, useScreenScope, caseSelection, searchResults } from "./useScreenScope";
import { Absence, api, ApiError, ExceptionRow, RunInfo } from "./api";
import { payrollOutcome, sourceName } from "./Absences";
import { confidence, ExtractionFacts, loadJourney, PayrollHistory, stamp } from "./Journey";
import { Card, Code, CODE_LABEL, Icon, OpenRefs, PageHead, SourcesLink, shortDate } from "./ui";
import { Loadable, useLoad } from "./useLoad";
import "./payroll.css";

type Draft = { code: string; note: string };
type Action = "approve" | "reject";
type Detail = "Evidence" | "Decision" | "History";
type CaseType = { label: string; rank: number };

function caseType(a: Absence): CaseType {
  if (a.decision === "deciding") return { label: "Decision in progress", rank: 5 };
  if (a.reason?.match(/payroll already holds|could not void|duplicate submission|payroll refused|payroll unavailable/i)) return { label: "Payroll conflict", rank: 0 };
  if (!a.payroll_id || !a.employee_id) return { label: "Verify identity", rank: 1 };
  if (!a.date || !a.shift) return { label: "Verify shift", rank: 2 };
  if (!a.code) return { label: "Code required", rank: 3 };
  return { label: "Rule review", rank: 4 };
}

function draftKey(a: Absence) {
  return JSON.stringify([a.id, a.source, a.source_ref, a.employee_id, a.date, a.shift, a.code, a.review_token]);
}

function CaseFile({ a, draft, onDraft, onDone, onOpen, onJourney, onReload, mode, onBusy }: {
  a: Absence; draft: Draft; onDraft: (value: Draft) => void; onDone: (receipt: string, resolved: boolean) => void;
  onOpen: OpenRefs; onJourney: (id: number) => void; onReload: () => void; mode?: string; onBusy: (busy: boolean) => void;
}) {
  const state = useLoad(() => loadJourney(a.id), [a.id]);
  const [detail, setDetail] = useState<Detail>("Evidence");
  const [confirm, setConfirm] = useState<Action | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);
  const hasOverride = !!draft.code && draft.code !== a.code;
  const lock = a.decision !== "held_for_review";
  const blockers = [!a.payroll_id && "A payroll employee is required.", !a.date && "A resolved absence date is required.", !draft.code && "Select a payroll code.", hasOverride && !draft.note.trim() && "Explain the code override in the audit note."].filter(Boolean);
  const reviewToken = a.review_token;
  const hasVersion = typeof reviewToken === "string" && reviewToken.trim().length > 0;
  const disabled = busy || lock || !!error || !hasVersion;
  const codes = [...new Set([...Object.keys(CODE_LABEL), ...(a.code ? [a.code] : [])])];
  useScreenScope("review_case", { ...caseSelection(a), tab: detail, status: payrollOutcome(a).label, category: caseType(a).label });
  const worker = a.employee_name ?? "Unidentified worker";
  const decide = async (action: Action) => {
    if (sending.current || disabled || !hasVersion || (action === "approve" && blockers.length) || confirm !== action) return;
    sending.current = true;
    onBusy(true); setBusy(true); setError("");
    try {
      const r = await api.decide(a.id, reviewToken, action, action === "approve" ? draft.code : null, draft.note.trim());
      const status = payrollOutcome({ decision: r.result, submission_id: r.submission_id ?? null, final_status: r.final_status ?? null });
      const receipt = r.submission_id && r.submission_id !== "DRY-RUN" ? " · " + r.submission_id : "";
      onDone("Case " + a.id + " · " + worker + " · " + status.label + receipt + (r.reason ? " · " + r.reason : ""),
        r.result === "written" || r.result === "rejected");
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409
        ? e.detail || "Refresh the queue and check the current case before confirming again."
        : e instanceof Error ? e.message : String(e));
      setConfirm(null);
    } finally {
      sending.current = false;
      setBusy(false); onBusy(false);
    }
  };

  return <section className="pay-case" aria-label={"Case " + a.id}>
    <div className="pay-case-head"><div><div className="pay-case-id">CASE {a.id} <span> / </span> {caseType(a).label}</div>
      <h2 translate={a.employee_name ? "no" : undefined}>{worker}</h2><p>{[a.building ?? "Building unknown", shortDate(a.date) || "Date unknown", a.shift && a.shift.toLowerCase() + " shift"].filter(Boolean).join(" · ")}</p></div>
      <button className="btn ghost sm" onClick={() => onJourney(a.id)}>Full journey <Icon name="arrow" size={13}/></button>
    </div>
    <div className="pay-hold"><Icon name="alert" size={17}/><div><b>Reason for review</b><p>{a.reason || "No hold reason was recorded."}</p></div></div>
    <nav className="pay-detail-tabs" aria-label="Case details">{(["Evidence","Decision","History"] as const).map(tab => <button key={tab} disabled={busy} aria-pressed={tab === detail} onClick={() => { setDetail(tab); setConfirm(null); }}>{tab}</button>)}</nav>
    <div className="pay-case-body">
      {detail === "Evidence" && <>
        <div className="pay-section-head"><h3>Original message</h3><SourcesLink title={sourceName(a.source) + " · " + a.source_ref} refs={[{ source: a.source, ref: a.source_ref }]} onOpen={onOpen} label="Source"/></div>
        <blockquote className="pay-quote">{a.message || "Message unavailable"}</blockquote>
        <p className="pay-caption">{sourceName(a.source)} · {a.source_ref} <span> / </span> Received {stamp(a.received_at)}{a.received_basis && " · " + a.received_basis}</p>
        <div className="pay-section-head"><h3>Identity and coding</h3>{a.employee_id && <SourcesLink title={worker} refs={[{ source: "employee", ref: a.employee_id }, ...(a.payroll_id ? [{ source: "payroll_employee", ref: String(a.payroll_id) }] : [])]} onOpen={onOpen} label="Roster"/>}</div>
        <dl className="pay-facts"><dt>Matched employee</dt><dd>{a.employee_name ? <span translate="no">{a.employee_name}</span> : "Unresolved"}{a.employee_id && " · " + a.employee_id}</dd>
          <dt>Payroll ID</dt><dd>{a.payroll_id ?? "Unresolved"}</dd>
          <dt>Case confidence</dt><dd>{confidence(a.confidence)}</dd>
          <dt>Proposed code</dt><dd><Code code={a.code}/> {a.code ? CODE_LABEL[a.code] ?? a.code : "No code proposed"}</dd>
          <dt>Coding rule</dt><dd>{a.rule || "No rule recorded"}</dd>
        </dl>
        {a.notes?.length > 0 && <ul className="pay-notes">{a.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
        <Loadable state={state} what="extraction and notice evidence">{j => <>
          <div className="pay-section-head"><h3>Extraction</h3>{j.extraction && <SourcesLink title="Stored extraction" refs={[{ source: j.extraction.source, ref: j.extraction.ref }]} onOpen={onOpen} label="Source"/>}</div>
          <ExtractionFacts record={j.extraction}/>
          <p className="small muted">{j.notice.hours === null ? "Notice could not be measured." : "Measured notice · " + Math.abs(j.notice.hours).toFixed(1) + " h " + (j.notice.hours < 0 ? "after" : "before") + " shift start."}</p>
        </>}</Loadable>
        <div className="pay-case-actions"><button className="btn" onClick={() => setDetail("Decision")}>Review decision <Icon name="arrow" size={14}/></button></div>
      </>}
      {detail === "History" && <><h3>Previous decisions and submissions</h3>
        <Loadable state={state} what="payroll history">{j => <PayrollHistory journey={j}/>}</Loadable></>}
      {detail === "Decision" && <>
        <h3>Payroll decision</h3>
        <div className="pay-rule"><Code code={a.code}/><p>{a.rule ?? "No coding rule was recorded."}</p></div>
        {!hasVersion && <div className="pay-problem" role="alert"><b>This case is missing its review version.</b>
          <p>Reload the queue to review the current case before confirming a decision.</p><button className="btn ghost sm" onClick={onReload}>Reload queue</button></div>}
        {lock && <p className="pay-hold" role="status">A decision is in progress for this case. Refresh the queue to check its outcome.</p>}
        <div className="pay-form"><label>Payroll code<select aria-label="Payroll code" value={draft.code} disabled={disabled || !!confirm} onChange={e => onDraft({ ...draft, code: e.target.value })}>
          <option value="">Select a payroll code</option>{codes.map(c => <option key={c} value={c}>{c} · {CODE_LABEL[c] ?? c}</option>)}
        </select></label>
        <label>Audit note <small>{hasOverride ? "Required for approval" : "Optional"}</small>
          <textarea aria-label="Decision note" placeholder={hasOverride ? "Explain why this code applies" : "Record the reason for this decision"} value={draft.note} disabled={disabled || !!confirm} onChange={e => onDraft({ ...draft, note: e.target.value })}/>
        </label></div>
        {!!blockers.length && <ul className="pay-notes">{blockers.map(text => <li key={String(text)}>{text}</li>)}</ul>}
        {error && <div className="pay-error" role="alert"><b>Decision could not be confirmed.</b><p>{error}</p><button className="btn ghost sm" onClick={onReload}>Refresh case status</button></div>}
        {confirm ? <div className="pay-confirm" role="group" aria-label="Confirm decision">
          <strong>{confirm === "approve" ? "Approve " + draft.code + " for " + worker + "?" : "Reject the absence for " + worker + "?"}</strong>
          <p>{confirm === "reject" ? "This records a rejection for the missed shift." : "This records your decision. Live payroll mode can submit this absence for 8 hours."}{mode && " Last run mode · " + mode + "."}</p>
          <div className="pay-case-actions"><button className="btn" disabled={disabled} onClick={() => decide(confirm)}>{busy ? "Recording…" : confirm === "reject" ? "Confirm rejection" : "Confirm approval"}</button><button className="btn ghost" disabled={busy} onClick={() => setConfirm(null)}>Back to draft</button></div>
        </div> : <div className="pay-case-actions">
          <button className="btn" disabled={disabled || blockers.length > 0} onClick={() => setConfirm("approve")}><Icon name="check" size={14}/>Review approval</button>
          <button className="btn ghost" disabled={disabled} onClick={() => setConfirm("reject")}>Review rejection</button>
        </div>}
      </>}
    </div>
  </section>;
}

function DataExceptions({ records, onOpen }: { records: ExceptionRow[]; onOpen: OpenRefs }) {
  const [id, setId] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const search = q.toLowerCase().trim();
  const list = records.filter(r => [r.source, r.record_ref, r.issue, r.action_taken].some(s => s?.toLowerCase().includes(search))).sort((a,b) => (a.confidence ?? 1) - (b.confidence ?? 1) || a.id - b.id);
  const row = list.find(r => r.id === id) ?? list[0];
  useScreenScope("review_exception", { source: row?.source, record_ref: row?.record_ref, exception_id: row?.id,
    ...searchResults(search, list, "matching_exception_ids", item => String(item.id)) });
  return <div className="pay-workspace"><nav className="pay-index" aria-label="Data exceptions">
    <div className="pay-index-head"><h2>Data exceptions</h2><span>{list.length}</span><input type="search" aria-label="Search data exceptions" placeholder="Search issues or source records" value={q} onChange={e => setQ(e.target.value)}/><small>Lowest confidence first</small></div>
    <div className="pay-index-list">{list.map(e => <button key={e.id} aria-pressed={row?.id === e.id} onClick={() => setId(e.id)}>
      <small>{sourceName(e.source)} <b>{confidence(e.confidence)}</b></small><strong>{e.issue}</strong><span>{e.record_ref}</span>
    </button>)}</div></nav>
    {row ? <section className="pay-case"><div className="pay-case-head"><div><div className="pay-case-id">EXCEPTION {row.id}</div><h2>{row.issue}</h2></div></div>
      <div className="pay-case-body"><dl className="pay-facts"><dt>Source</dt><dd>{sourceName(row.source)}</dd><dt>Source record</dt><dd>{row.record_ref}</dd><dt>Confidence</dt><dd>{confidence(row.confidence)}</dd><dt>Action taken</dt><dd>{row.action_taken || "None recorded"}</dd></dl>
      <SourcesLink title={row.issue} refs={[{ source: "exception", ref: (row.source + "|" + row.record_ref + "|" + row.issue).slice(0, 400) }, ...(row.refs ?? [])]} onOpen={onOpen} label="Inspect exception record"/></div></section> :
    <Card><p className="empty">{q ? "No exceptions match your search." : "No low-confidence exceptions were recorded."}</p></Card>}
  </div>;
}

export function ReviewQueue({ onOpen, onJourney, initialId, run, onDecision }: {
  onOpen: OpenRefs; onJourney: (id: number) => void; initialId?: number; run?: RunInfo | null; onDecision?: () => void;
}) {
  const state = useLoad(api.review);
  const [selected, setSelected] = useState<number | null>(initialId ?? null);
  const [section, setSection] = useState<"absences" | "exceptions">("absences");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("priority");
  const [receipt, setReceipt] = useState("");
  const [busy, setBusy] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  useEffect(() => { setSelected(initialId ?? null); setSection("absences"); setQ(""); }, [initialId]);
  return <div className="task-page pay-page"><PageHead title="Review queue" actions={<button className="btn ghost sm" disabled={busy || state.loading} onClick={state.reload}>Refresh queue</button>}>
    Resolve held absences and inspect uncertain source records.
  </PageHead>
  {receipt && <div className="pay-receipt" role="status">{receipt}<button aria-label="Dismiss receipt" onClick={() => setReceipt("")}><Icon name="x" size={14}/></button></div>}
  <Loadable state={state} what="the review queue">{d => {
    const search = q.trim().toLowerCase();
    const list = d.absences.filter(a => [a.employee_name, a.employee_id, a.building, a.message, a.reason, a.source_ref, String(a.id)].some(v => v?.toLowerCase().includes(search))).sort((a, b) => {
      if (sort === "priority") {
        const delta = caseType(a).rank - caseType(b).rank;
        if (delta) return delta;
      }
      if (sort !== "oldest") {
        const delta = (a.confidence ?? 1) - (b.confidence ?? 1);
        if (delta) return delta;
      }
      return (a.date ?? "9999").localeCompare(b.date ?? "9999") || a.id - b.id;
    });
    const gone = selected != null && !d.absences.some(a => a.id === selected);
    const active = gone ? undefined : list.find(a => a.id === selected) ?? list[0];
    const key = active && draftKey(active);
    return <>
      <ScreenScope section="review" fields={{ tab: section, sort: section === "absences" ? sort : undefined,
        ...(section === "absences" ? searchResults(search, list, "matching_case_ids", a => String(a.id)) : {}) }}/>
      <nav className="analysis-nav" aria-label="Review category"><button disabled={busy} aria-pressed={section === "absences"} onClick={() => setSection("absences")}>Held absences <b>{d.absences.length}</b></button>
        <button disabled={busy} aria-pressed={section === "exceptions"} onClick={() => setSection("exceptions")}>Data exceptions <b>{d.low_confidence_exceptions.length}</b></button></nav>
      {section === "exceptions" ? <DataExceptions records={d.low_confidence_exceptions} onOpen={onOpen}/> :
      <div className="pay-workspace">
        <nav className="pay-index" aria-label="Pending cases"><div className="pay-index-head"><h2>Pending cases</h2><span>{list.length}</span>
          <input type="search" aria-label="Search held absences" placeholder="Find a person, site or case" value={q} disabled={busy} onChange={e => setQ(e.target.value)}/>
          <select aria-label="Queue sort" value={sort} disabled={busy} onChange={e => setSort(e.target.value)}><option value="priority">Priority first</option><option value="confidence">Lowest confidence first</option><option value="oldest">Oldest absence first</option></select></div>
          <div className="pay-index-list">{list.map(a => <button disabled={busy} key={a.id} aria-pressed={a.id === active?.id} onClick={() => setSelected(a.id)}>
            <small><i className={"pay-dot " + (caseType(a).rank < 2 ? "failed" : "review")}/>{caseType(a).label}<b>#{a.id}</b></small>
            <strong translate={a.employee_name ? "no" : undefined}>{a.employee_name ?? "Unidentified worker"}</strong>
            <span>{a.building || "Building unknown"} · {shortDate(a.date) || "Date unknown"}</span>
          </button>)}</div>
        </nav>
        {active && key ? <CaseFile key={key} a={active} draft={drafts[key] ?? { code: active.code ?? "", note: "" }} onDraft={value => setDrafts(prev => ({ ...prev, [key]: value }))}
          onBusy={setBusy} onDone={(msg, resolved) => {
            setReceipt(msg); setSelected(resolved ? null : active.id);
            if (resolved) setDrafts(prev => { const next = { ...prev }; delete next[key]; return next; });
            state.reload(); onDecision?.();
          }}
          onReload={state.reload} onOpen={onOpen} onJourney={onJourney} mode={run?.summary.payroll_mode}/> :
        <Card><p className="empty">{gone ? "Case " + selected + " is no longer in the review queue." : search ? "No pending cases match your search." : "No absences are waiting for review."}</p>{gone && <button className="btn ghost sm" onClick={() => setSelected(null)}>Show current queue</button>}</Card>}
      </div>}
    </>;
  }}</Loadable></div>;
}
