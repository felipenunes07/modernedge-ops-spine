import { KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { useScreenScope, evidenceRef, searchResults } from "./useScreenScope";
import { FinancialExplanation } from "./FinancialExplanation";
import { api, SourceProof, Ref, SourceRecord } from "./api";
import { Drawer, Icon, money } from "./ui";
import { AskEvidence, displayFigure, FigureCalculation, MetricGuide, reconciliationStatus, type EvidenceStatus } from "./MetricGuide";
import "./evidence.css";

const LABELS: Record<string, string> = {
  pipeline_run: "Pipeline execution",
  employee: "HR roster", punch: "Time clock punch", reception_log: "Reception call-out log",
  area_manager_chat: "Area managers' chat", reception_log_extraction: "Model reading (reception)",
  area_manager_chat_extraction: "Model reading (chat)", dispatch_posting: "Dispatch posting",
  dispatch_worker: "Dispatch worker", payroll_employee: "Payroll employee", invoice_line: "Invoice register line",
  gl_line: "General ledger line", ar_document: "Open receivable", contract: "Client agreement, as amended",
  contract_document: "Contract document", exception: "Exception", labor_budget: "Labor budget row", paf: "Personnel Action Form",
  finance_customer: "ERP customer", finance_site: "ERP site", finance_entity: "ERP entity", dispatch_site: "Dispatch site",
  payroll_code: "Payroll code", ta_site_code: "Time clock site code",
};

const fieldLabel = (key: string) => key.replace(/_/g, " ").replace(/\bid\b/gi, "ID").replace(/^./, first => first.toUpperCase());
export const sourceLabel = (source: string) => LABELS[source] ?? fieldLabel(source);
const recordKey = ({ source, ref }: Ref) => JSON.stringify([source, ref]);
const recordCount = (count: number) => `${count} record${count === 1 ? "" : "s"}`;
const PAGE_SIZE = 40;

const previewFields: Record<string, string[]> = {
  invoice_line: ["invoice", "site", "type", "amount", "description"],
  gl_line: ["entity", "dept", "account_name", "week_ending", "amount"],
  ar_document: ["doc_type", "doc_no", "customer", "due_date", "amount"],
  employee: ["first_name", "last_name", "job_class", "employment_type", "resolved_home_building"],
  punch: ["name", "kind", "at", "site_text"], contract: ["name", "client", "pricing"],
  dispatch_posting: ["shift_date", "shift", "reason", "status", "absent_employee_text"],
  reception_log: ["caller", "text"], area_manager_chat: ["caller", "text"],
};

function preview(record: SourceRecord) {
  const { data } = record;
  return (previewFields[record.source] ?? Object.keys(data)).flatMap(key => {
    const value = data[key];
    if ((typeof value !== "string" && typeof value !== "number") || String(value).trim() === "") return [];
    return [key === "amount" && Number.isFinite(Number(value)) ? money(value) : String(value)];
  }).slice(0, 5).join(" · ");
}

function Value({ value }: { value: unknown }) {
  if (value === "" || value == null) return <span className="muted">No value</span>;
  if (Array.isArray(value)) return value.length
    ? <ul className="source-values">{value.map((item, index) => <li key={index}><Value value={item} /></li>)}</ul>
    : <span className="muted">Empty list</span>;
  if (typeof value === "object") return <Fields data={value as Record<string, unknown>} />;
  return <span className="source-value">{String(value)}</span>;
}

function Fields({ data }: { data: Record<string, unknown> }) {
  const fields = Object.entries(data);
  if (!fields.length) return <p className="small muted">No fields were stored.</p>;
  return <dl className="source-fields">{fields.map(([key, value]) =>
    <div key={key}><dt title={key}>{fieldLabel(key)}</dt><dd><Value value={value} /></dd></div>
  )}</dl>;
}

function navigateRows(event: KeyboardEvent<HTMLDivElement>) {
  const target = event.target;
  if (!(target instanceof HTMLButtonElement) || !target.classList.contains("source-toggle")) return;
  const rows = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>(".source-toggle"));
  const index = rows.indexOf(target);
  let next = index;
  switch (event.key) {
    case "ArrowDown": next = Math.min(index + 1, rows.length - 1); break;
    case "ArrowUp": next = Math.max(index - 1, 0); break;
    case "Home": next = 0; break;
    case "End": next = rows.length - 1; break;
    default: return;
  }
  event.preventDefault();
  rows[next]?.focus();
}

export function SourcePanel({ title, refs, proof, period, onClose }: { title: string; refs: Ref[]; proof?: SourceProof; period?: string; onClose: () => void }) {
  const recordsList = useRef<HTMLDivElement>(null);
  const requested = useMemo(() => [...new Map(refs.map(ref => [recordKey(ref), ref])).values()]
    .sort((a, b) => sourceLabel(a.source).localeCompare(sourceLabel(b.source)) || a.ref.localeCompare(b.ref, undefined, { numeric: true })), [refs]);
  const [records, setRecords] = useState<Map<string, SourceRecord> | null>(null);
  const [support, setSupport] = useState<{ title: string; refs: Ref[] } | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [open, setOpen] = useState("");
  const [search, setSearch] = useState("");
  const [source, setSource] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);

  useEffect(() => {
    let active = true;
    setRecords(null); setError(""); setSearch(""); setSource(""); setLimit(PAGE_SIZE); setOpen("");
    async function read() {
      const found = new Map<string, SourceRecord>();
      for (let i = 0; i < requested.length && active; i += 500) {
        const batch = await api.sources(requested.slice(i, i + 500));
        batch.forEach(record => found.set(recordKey(record), record));
      }
      if (!active) return;
      setRecords(found);
      if (found.size === 1 && requested.length === 1) setOpen(recordKey(requested[0]));
    }
    read().catch(reason => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [requested, attempt]);

  const entries = useMemo(() => requested.map(ref => {
    const key = recordKey(ref);
    const record = records?.get(key);
    const summary = record ? preview(record) : "";
    const searchable = [ref.source, sourceLabel(ref.source), ref.ref, summary, JSON.stringify(record?.data)].join(" ").toLowerCase();
    return { ...ref, key, record, summary, searchable };
  }), [requested, records]);
  const sourceTypes = [...new Set(requested.map(ref => ref.source))];
  const query = search.trim().toLowerCase();
  const matches = entries.filter(entry => (!source || entry.source === source) && entry.searchable.includes(query));
  const visible = matches.slice(0, limit);
  const missing = entries.filter(entry => !entry.record).length;

  const metric = proof?.metric ?? (proof?.kind === "margin" ? "gross_margin" : "unbilled_coverage_dollars");
  let value = "";
  if (proof?.kind === "figure") value = displayFigure(metric, proof.value);
  if (proof?.kind === "coverage") value = displayFigure(metric, proof.selected ?? proof.amount);
  if (proof?.kind === "margin") {
    const laborKnown = proof.labor != null && proof.labor !== "" && Number.isFinite(Number(proof.labor));
    const revenueKnown = proof.revenue != null && proof.revenue !== "" && Number.isFinite(Number(proof.revenue));
    const margin = Number(proof.revenue) - Number(proof.labor);
    value = !revenueKnown ? "Unavailable" : !laborKnown ? "Pending allocation" : metric === "gross_margin_pct" && !Number(proof.revenue) ? "No revenue" :
      displayFigure(metric, metric === "gross_margin_pct" ? margin / Number(proof.revenue) : margin);
  }
  const guide = (coverageStatus?: EvidenceStatus, missingAmount=false) => {
    if (!proof) return null;
    let status=coverageStatus;
    const selectedValue=missingAmount && metric==="unbilled_coverage_dollars" ? "Unavailable" : value;
    if (!status && ["Unavailable","Pending allocation","No revenue"].includes(selectedValue)) status={label:"Unavailable",detail:selectedValue==="Pending allocation" ? "The shared ledger department still needs a building allocation." : selectedValue==="No revenue" ? "Zero service-month revenue leaves the percentage undefined." : "The selected figure has a missing input."};
    if (!status && (error || (records && missing>0))) status={label:"Evidence incomplete",detail:"Some contributing source records could not be retrieved."};
    if (!status && proof.kind==="figure") status=reconciliationStatus(proof,proof.tie);
    return <MetricGuide metric={metric} scope={proof.scope ?? proof.building} period={period} value={selectedValue} status={status}
      onRecords={requested.length && records ? () => { recordsList.current?.focus(); recordsList.current?.scrollIntoView({block:"start"}); } : undefined}/>;
  };
  const selected = visible.find(entry => entry.key === open) ?? (requested.length === 1 ? requested[0] : undefined);
  useScreenScope("evidence", { metric: proof ? metric : undefined, building: proof?.building, period, displayed_value: value,
    source_filter: source, displayed_count: visible.length, ...searchResults(query, matches, "matching_refs", r => r.source + ":" + evidenceRef(r)),
    source: selected?.source, record_ref: evidenceRef(selected), source_types: sourceTypes.slice(0, 8) });
  return <Drawer onClose={onClose} head={<>
    <div className="eyebrow">Source evidence</div><h2 className="source-origin">{title}</h2>
    <div className="small muted">{requested.length} source record{requested.length === 1 ? "" : "s"}</div>
  </>}>
    {proof?.kind === "figure" && <FigureCalculation proof={proof} refs={requested} records={records} onOpen={(name, links) => setSupport({title:name,refs:links})}/>}
    {proof?.kind === "figure" && proof.tie && <section className="metric-tie"><h3>Portfolio reconciliation</h3>
      <p>{proof.tie.left_label} {money(proof.tie.left)} · {proof.tie.right_label} {money(proof.tie.right)} · difference {money(proof.tie.diff)}.</p>
      {proof.tie.refs.length > 0 && <button className="link small" onClick={()=>setSupport({title:"Portfolio reconciliation · "+proof.tie!.check,refs:proof.tie!.refs})}>Reconciliation records</button>}</section>}
    {proof && proof.kind !== "figure" && <FinancialExplanation proof={proof} refs={requested} methodology={guide} onOpen={(name, links) => setSupport({title:name,refs:links})}/>}
    {proof ? (proof.kind === "coverage" ? null : guide()) : <p className="metric-raw-ask"><AskEvidence subject={title} records={requested} period={period}/></p>}
    {error ? <div className="card load-error" role="alert"><strong>Could not load the records.</strong>
      <span className="muted">{error}</span><button className="btn ghost sm" onClick={() => setAttempt(value => value + 1)}>Retry</button></div>
    : !records ? <p className="small muted" role="status">Loading source records…</p>
    : !requested.length ? <p className="empty">No contributing records are available for this selection.</p>
    : <div className="source-explorer" tabIndex={-1} ref={recordsList} aria-label="Contributing source records">
      <div className="source-filters">
        <label>Find a record<input type="search" aria-label="Search source records" placeholder="Record ID or text" value={search}
          onChange={event => { setSearch(event.target.value); setLimit(PAGE_SIZE); }} /></label>
        <label>Source type<select aria-label="Source type" value={source} onChange={event => { setSource(event.target.value); setLimit(PAGE_SIZE); }}>
          <option value="">All sources</option>{sourceTypes.map(type => <option value={type} key={type}>{sourceLabel(type)}</option>)}
        </select></label>
      </div>
      <div className="source-status" role="status"><span>{recordCount(matches.length)}{source || query ? ` of ${requested.length}` : ""}</span>
        {missing > 0 && <span className="warn">{missing} unavailable in storage</span>}</div>
      {!matches.length && <div className="source-empty"><p>No records match these filters.</p><button className="link small"
        onClick={() => { setSearch(""); setSource(""); setLimit(PAGE_SIZE); }}>Clear filters</button></div>}
      <div onKeyDown={navigateRows}>
        {visible.map((entry, index) => {
          const expanded = entry.key === open;
          return <div key={entry.key}>
            {(index === 0 || entry.source !== visible[index - 1].source) && <h3 className="source-group">{sourceLabel(entry.source)}</h3>}
            <div className="record source-record">
              {entry.record ? <>
                <button className="rowlink source-toggle" aria-expanded={expanded} onClick={() => setOpen(expanded ? "" : entry.key)}>
                  <span className="source-copy"><b className="mono" translate="no">{entry.ref}</b>{entry.summary && <span>{entry.summary}</span>}</span>
                  <span className="source-chevron" aria-hidden="true">›</span>
                </button>
                {expanded && <Fields data={entry.record.data} />}
              </> : <div className="source-missing"><Icon name="alert" size={15} /><div><b className="mono" translate="no">{entry.ref}</b><p>Record unavailable in storage.</p></div></div>}
            </div>
          </div>;
        })}
      </div>
      {visible.length < matches.length && <button className="btn ghost sm" onClick={() => setLimit(value => value + PAGE_SIZE)}>Show {Math.min(PAGE_SIZE, matches.length - visible.length)} more records</button>}
    </div>}
    {support && <SourcePanel title={support.title} refs={support.refs} period={period} onClose={() => setSupport(null)}/>}
  </Drawer>;
}
