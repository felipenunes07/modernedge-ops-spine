import type { Ref, SourceRecord } from "./api";
import { money, type OpenRefs } from "./ui";

function cents(value: unknown) {
  if (typeof value !== "number" && (typeof value !== "string" || !value.trim())) return null;
  const result = Math.round(Number(value) * 100);
  return Number.isSafeInteger(result) ? result : null;
}

export function ArCalculation({ value, refs, records, onOpen }: {
  value: string | number; refs: Ref[]; records: Map<string, SourceRecord> | null; onOpen: OpenRefs;
}) {
  if (!records) return null;
  const expected = cents(value);
  const documents = refs.flatMap(ref => {
    const record = records.get(JSON.stringify([ref.source, ref.ref]));
    const face = cents(record?.data.amount), net = cents(record?.open_amount);
    const type = record?.data.doc_type;
    if (ref.source !== "ar_document" || !record || typeof type !== "string" || !type || face === null || net === null) return [];
    const invoice = type === "INV" || type === "DM";
    return [{ ref, type, face, net, invoice, applied: invoice ? face - net : 0 }];
  });
  if (documents.length !== refs.length) return <p className="small warn">The original amount or stored open balance is unavailable for {refs.length - documents.length} of {refs.length} linked documents. A complete calculation requires both.</p>;
  if (!documents.length) return <p className="metric-equation">{expected === 0 ? "No open documents contribute to this zero balance." : "No source documents are linked to this reported balance."}</p>;
  const gross = documents.reduce((sum, d) => sum + (d.invoice ? d.face : 0), 0);
  const payments = documents.reduce((sum, d) => sum + d.applied, 0);
  const total = documents.reduce((sum, d) => sum + d.net, 0);
  const nonInvoice = documents.filter(d => !d.invoice);
  const groups = new Map<string, number>();
  for (const d of nonInvoice) {
    const label = d.type === "CM" ? "Credit memos" : d.type === "PMT" ? "Unapplied cash" : "Other open documents";
    groups.set(label, (groups.get(label) ?? 0) + d.net);
  }
  const usd = (n: number) => money(n / 100);
  return <div className="ar-calculation">
    <p className="metric-equation">{usd(gross)} invoice and debit memo face amounts − {usd(payments)} applied payments
      {[...groups].map(([label, n]) => <span key={label}> {n < 0 ? "−" : "+"} {usd(Math.abs(n))} {label.toLowerCase()}</span>)} = <strong>{usd(total)} open</strong></p>
    {expected !== null && expected !== total && <p className="small warn">Document balances differ from the selected figure by {usd(total - expected)}.</p>}
    <details><summary>Document balances ({documents.length})</summary>
      <p className="small muted">Applied payments equal the original invoice amount less its stored open balance.</p>
      <ul className="metric-parts">{documents.map(d => <li key={d.ref.ref}>
        <button type="button" className="link small" onClick={() => onOpen("Open receivable · " + d.ref.ref, [d.ref])}>{d.ref.ref}</button>
        <span>{d.invoice ? usd(d.face) + " − " + usd(d.applied) + " = " : ""}{usd(d.net)} open</span>
      </li>)}</ul>
    </details>
  </div>;
}
