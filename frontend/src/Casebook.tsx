import { useState, type ReactNode } from "react";
import { useScreenScope, caseSelection, searchResults } from "./useScreenScope";
import { Absence, api, chargesTotal, Coverage, isBillableCoverage, Ref } from "./api";
import { payrollOutcome, sourceName } from "./Absences";
import { JourneyData, loadJourney, stamp } from "./Journey";
import { CODE_LABEL, Icon, money, OpenRefs, shortDate } from "./ui";
import { InfoMark, MetricHelp } from "./MetricInfo";
import { Loadable, useLoad } from "./useLoad";
import "./casebook.css";

const needsReview = (a: Absence) => a.decision === "held_for_review" || a.decision === "deciding";
const identity = (a: Absence) => a.employee_name || "Unidentified employee";

function EvidenceLink({ label, title, refs, onOpen }: { label: string; title: string; refs: Ref[]; onOpen: OpenRefs }) {
  return <button type="button" className="case-link" onClick={() => onOpen(title, refs)}>
    {label}<Icon name="link" size={12}/>
  </button>;
}

function LedgerLine({ label, value, detail, children }: { label: string; value: string; detail?: string; children?: ReactNode }) {
  return <div className="case-line">
    <span className="case-field">{label}</span>
    <div className="case-reading"><strong>{value}</strong>{detail && <small>{detail}</small>}</div>
    {children && <div className="case-links">{children}</div>}
  </div>;
}

function CaseEvidence({ data, onOpen }: { data: JourneyData; onOpen: OpenRefs }) {
  const { absence: a, message, notice, coverage, building } = data;
  const origin = { source: a.source, ref: a.source_ref };
  const hours = notice.hours;
  const advance = hours === null ? "Notice unavailable" : Math.abs(hours).toFixed(1) + (hours < 0 ? " h after shift start" : " h before shift start");
  const report = message?.data.text ?? a.message;
  return <>
    <section className="case-message" aria-label="Original report">
      <header><strong>{sourceName(a.source)}</strong><span>{a.received_at ? stamp(a.received_at) : "Receipt time unknown"}</span>
        <EvidenceLink label="Original record" title={sourceName(a.source) + " · " + a.source_ref} refs={[origin]} onOpen={onOpen}/>
      </header>
      {report ? <blockquote>{String(report)}</blockquote> : <p>Original message text unavailable.</p>}
    </section>
    <section className="case-ledger" aria-label="Decision and settlement">
      <h4>Decision and settlement</h4>
      <LedgerLine label="Notice" value={advance} detail={[a.received_basis, notice.hours !== null && notice.required != null ? notice.required + " h notice threshold" : null].filter(Boolean).join(" · ")}/>
      <LedgerLine label="Payroll rule" value={a.code ? [a.code, CODE_LABEL[a.code]].filter(Boolean).join(" · ") : "No code assigned"}
        detail={a.rule || "No rule recorded."}>
        {data.extraction && <EvidenceLink label="Extraction" title={"Extraction · " + a.source_ref} refs={[{ source: data.extraction.source, ref: data.extraction.ref }]} onOpen={onOpen}/>}
      </LedgerLine>
      <LedgerLine label="Payroll status" value={payrollOutcome(a).label}
        detail={[a.submission_id && a.submission_id !== "DRY-RUN" ? a.submission_id : null, a.reason && a.reason !== a.rule ? a.reason : null].filter(Boolean).join(" · ")}>
        {needsReview(a) && <a className="case-link" href={"#/review/" + a.id}>Review case <Icon name="arrow" size={12}/></a>}
      </LedgerLine>
      {coverage.length === 0 && <LedgerLine label="Dispatch" value="No linked posting" detail="No coverage or invoice can be traced from this case."/>}
      {coverage.map(c => {
        const filled = c.status === "FILLED";
        const posting = { source: "dispatch_posting", ref: c.posting_id };
        const terms = building ? [{ source: "contract", ref: building.name }] : [];
        const included = building?.coverage_billable === false;
        const invoiceValue = c.invoice_ref ? (c.invoiced_amount == null ? "Invoice amount unavailable" : money(c.invoiced_amount) + " invoiced")
          : c.billable != null ? money(c.billable) + " awaiting invoice" : included ? "Included in contract" : "Contract amount unavailable";
        return <div key={c.posting_id} className="case-posting">
          <LedgerLine label="Shift coverage" value={filled ? c.covering_name || "Covered · worker unnamed" : c.status || "Status unavailable"}
            detail={[c.fill_type === "OT" ? "Overtime" : c.fill_type, c.posting_id, c.on_site_in && c.on_site_out ? c.on_site_in.slice(11,16) + "–" + c.on_site_out.slice(11,16) : null].filter(Boolean).join(" · ")}>
            <EvidenceLink label="Posting" title={"Dispatch · " + c.posting_id} refs={[posting]} onOpen={onOpen}/>
          </LedgerLine>
          {(filled || c.billable != null || c.invoice_ref) && <LedgerLine label="Client billing" value={invoiceValue}
            detail={[c.invoice_ref || null, c.invoice_ref && c.billable != null ? money(c.billable) + " contract value" : null].filter(Boolean).join(" · ")}>
            {c.invoice_ref ? <EvidenceLink label="Invoice line" title={"Invoice · " + c.invoice_ref} refs={[{ source: "invoice_line", ref: c.invoice_ref }]} onOpen={onOpen}/>
              : terms.length > 0 && <EvidenceLink label="Contract" title={building!.name + " · coverage terms"} refs={terms} onOpen={onOpen}/>}
          </LedgerLine>}
        </div>;
      })}
    </section>
  </>;
}

function CaseResult({ data, onOpen }: { data: JourneyData; onOpen: OpenRefs }) {
  const a = data.absence;
  if (needsReview(a)) return <a className="case-outcome is-open" href={"#/review/" + a.id}>
    <small>Payroll decision</small><strong>Needs review</strong>
  </a>;
  const charges = data.coverage.filter(isBillableCoverage);
  if (charges.length !== 1) return null;
  const c = charges[0];
  const value = c.invoice_ref ? c.invoiced_amount : c.billable;
  if (value == null) return null;
  const ref = c.invoice_ref ? {source:"invoice_line", ref:c.invoice_ref} : {source:"dispatch_posting", ref:c.posting_id};
  return <button className={"case-outcome" + (c.invoice_ref ? "" : " is-open")}
    onClick={() => onOpen((c.invoice_ref ? "Invoice line · " : "Unbilled posting · ") + ref.ref, [ref],
      !c.invoice_ref ? {kind:"coverage", amount:value} : undefined)}>
    <small>{c.invoice_ref ? "Invoiced coverage" : "Awaiting invoice"} <Icon name="link" size={11}/></small>
    <strong>{money(value)}</strong>
  </button>;
}

function CaseSheet({ absence, onJourney, onOpen }: { absence: Absence; onJourney: (id: number) => void; onOpen: OpenRefs }) {
  const state = useLoad(() => loadJourney(absence.id), [absence.id]);
  return <article className="case-sheet" aria-label="Selected call-out">
    <header className="case-heading">
      <div><span className="case-meta">Case {absence.id}</span><h3 translate="no">{identity(absence)}</h3>
        <p><span translate="no">{absence.building || "Unresolved building"}</span> · {shortDate(absence.date) || "Date unknown"}{absence.shift && " · " + absence.shift.toLowerCase() + " shift"}</p>
      </div>
      <div className="case-heading-tools">
        {state.data && <CaseResult data={state.data} onOpen={onOpen}/>}
        <button type="button" className="case-link" onClick={() => onJourney(absence.id)}>Full history <Icon name="arrow" size={14}/></button>
      </div>
    </header>
    <Loadable state={state} what="this call-out’s evidence">{data => <CaseEvidence data={data} onOpen={onOpen}/>}</Loadable>
  </article>;
}

type DispatchSummary = { eligible: number; filled: number; refs: Ref[] } | null;

function JourneySummary({ absences, coverage, dispatch, month, onOpen }: {
  absences: Absence[]; coverage: ReturnType<typeof useLoad<Coverage[]>>; dispatch: DispatchSummary; month: string; onOpen: OpenRefs;
}) {
  const coded = absences.filter(a => a.decision === "written" && a.code);
  const codes = new Set(coded.map(a => a.code));
  const channels = new Map<string, number>();
  const statuses = new Map<string, number>();
  for (const a of absences) {
    const channel = sourceName(a.source);
    channels.set(channel, (channels.get(channel) ?? 0) + 1);
    const outcome = payrollOutcome(a);
    const label = outcome.key === "unverified" ? "unverified" : outcome.key === "held" ? "held" : outcome.label.toLowerCase();
    statuses.set(label, (statuses.get(label) ?? 0) + 1);
  }
  const describe = (counts: Map<string, number>) => [...counts].map(([label, count]) => count + " " + label).join(" · ");
  const posted = statuses.get("posted") ?? 0;
  statuses.delete("posted");
  const postings = coverage.data?.filter(c => c.status !== "CANCELLED");
  const filled = postings?.filter(c => c.status === "FILLED");
  const billable = filled?.filter(isBillableCoverage);
  const matched = billable?.filter(c => c.invoice_ref);
  const unpaid = billable?.filter(c => !c.invoice_ref);
  const unavailable = coverage.error ? "Unavailable" : "Loading…";
  return <section className="journey-summary" aria-label="Call-out overview">
    <header><h2>Call-out overview</h2><span>{month}</span></header>
    <div className="journey-summary-grid">
      <div className="journey-measure metric-with-help"><a href="#/absences"><span>Reported absences</span><strong>{absences.length}</strong><small>{describe(channels) || "No reports this period"}</small></a>
        <MetricHelp label="Reported absences" value={absences.length} definition="Counts each absence case in the service-period register, including cases awaiting review. One original report can cover more than one shift. The channel totals count the cases attributed to each original reporting channel." refs={absences.map(a=>({source:a.source,ref:a.source_ref}))} onOpen={onOpen}/></div>
      <div className="journey-measure metric-with-help"><a href="#/overview/workforce"><span>Article 14 coding</span><strong>{codes.size} {codes.size === 1 ? "code" : "codes"}</strong><small>{coded.length} coded decisions</small></a><MetricHelp label="Article 14 coding" value={codes.size + " distinct codes"} definition={`Count distinct payroll codes across the ${coded.length} written decisions that have a code.`} refs={coded.map(a=>({source:a.source,ref:a.source_ref}))} onOpen={onOpen}/></div>
      <div className="journey-measure metric-with-help"><a href="#/absences"><span>Payroll confirmation</span><strong>{posted} posted</strong><small>{describe(statuses) || "No other outcomes"}</small></a>
        <MetricHelp label="Payroll confirmation" value={posted + " posted"} definition="Counts absences with a written payroll decision and a final POSTED status for this service period." refs={absences.filter(a=>payrollOutcome(a).key==="posted").map(a=>({source:a.source,ref:a.source_ref}))} onOpen={onOpen}/></div>
      <button type="button" aria-haspopup="dialog" aria-label="Dispatch coverage calculation and sources" onClick={() => onOpen("Portfolio dispatch postings", dispatch?.refs ?? [], {kind:"operations",metric:"fill_rate"})}>
        <span className="metric-inline-label">Dispatch coverage <InfoMark/></span><strong>{dispatch ? dispatch.filled + " / " + dispatch.eligible : "View rate"}</strong><small>Filled / eligible postings</small></button>
      <div className="journey-measure metric-with-help"><a href="#/billing"><span>Coverage invoiced</span><strong>{matched && billable ? matched.length + " / " + billable.length : unavailable}</strong>
        <small>{unpaid ? (chargesTotal(unpaid) === null ? "Pending pricing" : money(chargesTotal(unpaid)!)) + " awaiting invoice" : "Matched / billable shifts"}</small></a>
        <MetricHelp label="Coverage invoiced" value={matched && billable ? matched.length + " / " + billable.length : unavailable} definition="Count matched invoice lines among filled shifts with billable terms or an invoice. An outstanding charge remains pending while its price is incomplete." refs={billable?.map(c=>({source:"dispatch_posting",ref:c.posting_id}))} onOpen={onOpen}/></div>
    </div>
    {coverage.error && <p role="alert">Coverage totals unavailable. <button className="case-link" onClick={coverage.reload}>Retry</button></p>}
  </section>;
}

export function Casebook({ absences, month, dispatch, exceptions, onJourney, onOpen }: {
  absences: Absence[]; month: string; dispatch: DispatchSummary; exceptions?: number; onJourney: (id: number) => void; onOpen: OpenRefs;
}) {
  const [query, setQuery] = useState("");
  const [onlyReview, setOnlyReview] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const [expanded, setExpanded] = useState(false);
  const coverage = useLoad(api.coverage);
  const search = query.trim().toLowerCase();
  const reviewCount = absences.filter(needsReview).length;
  const records = absences.filter(a => (!onlyReview || needsReview(a)) && [identity(a), a.building, a.date, a.code, a.source_ref, a.employee_id, "Case " + a.id]
    .some(part => part?.toLowerCase().includes(search))).sort((a,b) => (b.date || "").localeCompare(a.date || "") || b.id - a.id);
  const active = records.find(a => a.id === selected) ?? records[0];
  const unpaid = coverage.data?.filter(c => isBillableCoverage(c) && !c.invoice_ref);
  useScreenScope("callout", { ...caseSelection(active), filter: onlyReview ? "Needs review" : "All",
    status: active && payrollOutcome(active).label, ...searchResults(search, records, "matching_case_ids", a => String(a.id)) });
  return <section className="casebook">
    <JourneySummary absences={absences} coverage={coverage} dispatch={dispatch} month={month} onOpen={onOpen}/>
    <header className="casebook-header"><h2>Call-out investigation</h2></header>
    <div className="casebook-workspace">
      <aside className="case-index" data-expanded={expanded} aria-label="Call-out register">
        <button type="button" className="case-index-mobile" aria-label="Choose a call-out" aria-expanded={expanded} aria-controls="case-index-content"
          onClick={() => setExpanded(!expanded)}>Choose a call-out <span>{records.length}</span><Icon name={expanded ? "x" : "search"} size={15}/></button>
        <div className="case-index-body" id="case-index-content">
          <label className="case-search"><Icon name="search" size={14}/><input type="search" aria-label="Search call-outs" placeholder="Search name, site or case" value={query} onChange={e => setQuery(e.target.value)}/></label>
          <div className="case-filters"><button aria-pressed={!onlyReview} onClick={() => setOnlyReview(false)}>All {absences.length}</button>
            <button aria-pressed={onlyReview} onClick={() => setOnlyReview(true)}>Needs review {reviewCount}</button></div>
          <div className="case-index-count" aria-live="polite">{records.length} {records.length === 1 ? "case" : "cases"} · Newest first</div>
          <div className="case-results">{records.map(a => <button type="button" key={a.id} className="case-result" aria-pressed={active?.id === a.id}
            onClick={() => {setSelected(a.id);setExpanded(false);}}>
            <span><strong translate="no">{identity(a)}</strong><small><span translate="no">{a.building || "Unresolved building"}</span>{needsReview(a) && <em className="case-review-mark"> · Review</em>}</small></span>
            <time dateTime={a.date || undefined}>{a.date ? new Date(a.date + "T12:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "—"}</time>
          </button>)}</div>
        </div>
      </aside>
      {active ? <CaseSheet key={active.id} absence={active} onOpen={onOpen} onJourney={onJourney}/> : <div className="case-empty" role="status">
        <h3>{absences.length ? "No matching call-outs" : "No call-outs in this period"}</h3>
        {(query || onlyReview) && <button className="case-link" onClick={() => { setQuery(""); setOnlyReview(false); }}>Clear filters</button>}
      </div>}
    </div>
    <nav className="casebook-related" aria-label="Portfolio registers">
      <a href="#/absences">Payroll register <Icon name="arrow" size={12}/></a><a href="#/review">{reviewCount} awaiting review <Icon name="arrow" size={12}/></a>
      <a href="#/billing">{unpaid ? (chargesTotal(unpaid) === null ? "Pending pricing" : money(chargesTotal(unpaid)!)) + " unbilled across portfolio" : "Coverage billing"} <Icon name="arrow" size={12}/></a>
      <a href="#/quality">{exceptions != null ? exceptions + " data exceptions" : "Data quality"} <Icon name="arrow" size={12}/></a>
    </nav>
  </section>;
}
