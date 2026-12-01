import { useEffect, useState } from "react";
import { api, Ref, SourceRecord } from "./api";

const LABELS: Record<string, string> = {
  employee: "HR roster",
  punch: "Time clock punch",
  reception_log: "Reception call-out log",
  area_manager_chat: "Area managers' chat",
  reception_log_extraction: "Model extraction (reception)",
  area_manager_chat_extraction: "Model extraction (chat)",
  dispatch_posting: "Dispatch posting",
  dispatch_worker: "Dispatch worker",
  payroll_employee: "Payroll employee",
  invoice_line: "Invoice register line",
  gl_line: "General ledger line",
  ar_document: "Open receivables document",
  contract: "Client agreement (Schedule B, as amended)",
  exception: "Exception",
};

function Value({ v }: { v: unknown }) {
  if (v === null || v === undefined || v === "") return <span className="muted">none</span>;
  if (Array.isArray(v) || typeof v === "object") return <pre className="json">{JSON.stringify(v, null, 2)}</pre>;
  return <span>{String(v)}</span>;
}

export function SourcePanel({ title, refs, onClose }: { title: string; refs: Ref[]; onClose: () => void }) {
  const [records, setRecords] = useState<SourceRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setRecords(null);
    setError(null);
    api.sources(refs.slice(0, 200)).then((r) => setRecords([...r].sort((a, b) => (a.source + a.ref).localeCompare(b.source + b.ref, undefined, { numeric: true }))), (e) => setError(String(e)));
  }, [refs]);

  const missing = records ? refs.filter((r) => !records.some((x) => x.source === r.source && x.ref === r.ref)) : [];

  return (
    <aside className="panel" role="dialog" aria-label="Source records">
      <header>
        <div>
          <div className="eyebrow">Source records</div>
          <h2>{title}</h2>
          <div className="muted">{refs.length} record{refs.length === 1 ? "" : "s"}{refs.length > 200 ? ", first 200 shown" : ""}</div>
        </div>
        <button className="ghost" onClick={onClose} aria-label="Close">Close</button>
      </header>
      {error && <p className="bad">{error}</p>}
      {!records && !error && <p className="muted">Loading…</p>}
      {refs.length === 0 && <p className="muted">This figure is computed from no records (it is zero).</p>}
      {records?.map((r) => (
        <section key={`${r.source}/${r.ref}`} className="record">
          <div className="record-head">
            <span className="tag">{LABELS[r.source] ?? r.source}</span>
            <code>{r.ref}</code>
          </div>
          <table className="kv">
            <tbody>
              {Object.entries(r.data).map(([k, v]) => (
                <tr key={k}>
                  <th>{k}</th>
                  <td><Value v={v} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
      {missing.length > 0 && (
        <p className="bad">Not found in the stored sources: {missing.map((m) => `${m.source}/${m.ref}`).join(", ")}</p>
      )}
    </aside>
  );
}
