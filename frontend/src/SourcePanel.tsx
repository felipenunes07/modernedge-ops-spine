import { useEffect, useState } from "react";
import { api, Ref, SourceRecord } from "./api";
import { Badge, Drawer, money } from "./ui";

const LABELS: Record<string, string> = {
  employee: "HR roster", punch: "Time clock punch", reception_log: "Reception call-out log",
  area_manager_chat: "Area managers' chat", reception_log_extraction: "Model reading (reception)",
  area_manager_chat_extraction: "Model reading (chat)", dispatch_posting: "Dispatch posting",
  dispatch_worker: "Dispatch worker", payroll_employee: "Payroll employee", invoice_line: "Invoice register line",
  gl_line: "General ledger line", ar_document: "Open receivable", contract: "Client agreement, as amended",
  contract_document: "Contract document", exception: "Exception", labor_budget: "Labor budget row", paf: "Personnel Action Form",
  finance_customer: "ERP customer", finance_site: "ERP site", dispatch_site: "Dispatch site", ta_site_code: "Time clock site code",
};

/** One line that says what a record is, so a list of 90 ledger lines is readable before anything is expanded. */
function summary(r: SourceRecord): string {
  const d = r.data as Record<string, unknown>;
  const s = (k: string) => (d[k] === null || d[k] === undefined ? "" : String(d[k]));
  switch (r.source) {
    case "invoice_line": return `${s("invoice")} · ${s("site")} · ${s("type").toLowerCase()} · ${money(s("amount"))} · ${s("description")}`;
    case "gl_line": return `${s("entity")} dept ${s("dept")} · ${s("account_name").toLowerCase()} · week ending ${s("week_ending")} · ${money(s("amount"))}`;
    case "ar_document": return `${s("doc_type")} ${s("doc_no")} · ${s("customer")} · due ${s("due_date") || "n/a"} · ${money(s("amount"))}`;
    case "employee": return `${s("first_name")} ${s("last_name")} · ${s("job_class")} · ${s("employment_type").toLowerCase()} · ${s("resolved_home_building") || s("home_location")}`;
    case "punch": return `${s("name")} · ${s("kind")} · ${s("at").replace("T", " ")} · ${s("site_text")}`;
    case "dispatch_posting": return `${s("posting_id")} · ${s("shift_date")} ${s("shift")} · ${s("reason").toLowerCase()} · ${s("status").toLowerCase()} · for ${s("absent_employee_text")}`;
    case "reception_log": case "area_manager_chat": return `${s("caller")}: ${s("text")}`;
    case "contract": return `${s("name")} · ${s("client")} · ${s("pricing").toLowerCase().replace("_", " ")}`;
    default: return Object.values(d).filter((v) => typeof v === "string" || typeof v === "number").slice(0, 4).join(" · ");
  }
}

function Value({ v }: { v: unknown }) {
  if (v === null || v === undefined || v === "") return <span className="faint">none</span>;
  if (Array.isArray(v) || typeof v === "object") return <pre className="json">{JSON.stringify(v, null, 2)}</pre>;
  return <span>{String(v)}</span>;
}

export function SourcePanel({ title, refs, onClose }: { title: string; refs: Ref[]; onClose: () => void }) {
  const [records, setRecords] = useState<SourceRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    setRecords(null); setError(null); setOpen(null);
    if (!refs.length) { setRecords([]); return; }
    let active = true;
    async function readBatches() {
      const result: SourceRecord[] = [];
      for (let i = 0; i < refs.length && active; i += 500) {
        result.push(...await api.sources(refs.slice(i, i + 500)));
      }
      return result;
    }
    readBatches().then((r) => {
      if (!active) return;
      const sorted = [...r].sort((a, b) => (a.source + a.ref).localeCompare(b.source + b.ref, undefined, { numeric: true }));
      setRecords(sorted);
      if (sorted.length === 1) setOpen(`${sorted[0].source}/${sorted[0].ref}`);
    }, (e) => { if (active) setError(String(e)); });
    return () => { active = false; };
  }, [refs]);

  const groups = new Map<string, SourceRecord[]>();
  (records ?? []).forEach((r) => groups.set(r.source, [...(groups.get(r.source) ?? []), r]));
  const missing = records ? refs.filter((r) => !records.some((x) => x.source === r.source && x.ref === r.ref)) : [];

  return (
    <Drawer onClose={onClose} head={
      <>
        <div className="eyebrow">Where this figure comes from</div>
        <h2 style={{ marginTop: 2 }}>{title}</h2>
        <div className="small muted" style={{ marginTop: 4 }}>{refs.length} source record{refs.length === 1 ? "" : "s"}, exactly as the system read them</div>
      </>
    }>
      {error && <div className="card load-error"><strong>Could not load the records.</strong><span className="muted">{error}</span></div>}
      {!records && !error && <div className="stack">{[0, 1, 2].map((i) => <div key={i} className="skeleton" style={{ height: 44 }} />)}</div>}
      {refs.length === 0 && <p className="empty">No contributing records are available for this selection.</p>}
      {[...groups.entries()].map(([source, list]) => (
        <section key={source} style={{ marginBottom: 16 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
            <Badge tone="info">{LABELS[source] ?? source}</Badge><span className="small muted">{list.length}</span>
          </div>
          {list.map((r) => {
            const k = `${r.source}/${r.ref}`;
            const isOpen = open === k;
            return (
              <div key={k} className="record" style={{ padding: 0 }}>
                <button className="rowlink" style={{ width: "100%", padding: "9px 12px", display: "flex", gap: 10, fontWeight: 500 }} onClick={() => setOpen(isOpen ? null : k)} aria-expanded={isOpen}>
                  <span className="mono muted" style={{ flex: "none" }}>{r.ref}</span>
                  <span className="small" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: isOpen ? "normal" : "nowrap" }}>{summary(r)}</span>
                </button>
                {isOpen && (
                  <div style={{ padding: "0 12px 10px" }}>
                    <table className="kv"><tbody>{Object.entries(r.data).map(([kk, v]) => <tr key={kk}><th>{kk}</th><td><Value v={v} /></td></tr>)}</tbody></table>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      ))}
      {missing.length > 0 && <p className="crit small">Not found in the stored sources: {missing.map((m) => `${m.source}/${m.ref}`).join(", ")}</p>}
    </Drawer>
  );
}
