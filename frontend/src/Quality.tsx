import { useState } from "react";
import { api, ExceptionRow, RunInfo } from "./api";
import { Badge, Card, Icon, money, OpenRefs, PageHead, SourcesLink } from "./ui";
import { Loadable, useLoad } from "./useLoad";

const SOURCE_GROUP = (s: string) =>
  s.startsWith("reception") || s.startsWith("area_manager") ? "Call-out messages"
    : s.includes("INV_REG") || s.includes("AR_OPEN") || s.includes("GL_LABOR") || s.startsWith("finance") ? "Finance"
    : s.startsWith("dispatch") ? "Dispatch"
    : s.startsWith("time_attendance") || s.startsWith("ta_") ? "Time clock"
    : s.startsWith("payroll") ? "Payroll"
    : s.startsWith("hr_") || s.startsWith("personnel") || s.startsWith("labor_budget") ? "HR and budget"
    : s.endsWith(".pdf") ? "Contracts" : "Other";

export function Quality({ run, onOpen }: { run: RunInfo | null; onOpen: OpenRefs }) {
  const ex = useLoad(api.exceptions);
  const kpis = useLoad(api.kpis);
  const [open, setOpen] = useState<string | null>(null);
  const [q, setQ] = useState("");
  return (
    <div className="stack">
      <PageHead eyebrow="Can these numbers be trusted" title="Data quality">
        Where the sources disagreed, what the system decided, and whether the building figures add back to the ledgers.
        Every conflict is listed with the action taken and a confidence; nothing is resolved silently.
      </PageHead>

      <Card title="Tie-outs" sub="Building figures summed back to the finance reports">
        <div className="table-wrap">
          <table className="t">
            <thead><tr><th>Check</th><th>Scope</th><th className="r">Building figures</th><th className="r">Source total</th><th className="r">Difference</th><th>Result</th><th /></tr></thead>
            <tbody>{(run?.ties ?? []).map((t, i) => {
              const rel = Number(t.right) ? (Number(t.diff) / Number(t.right)) * 100 : 0;
              return (
                <tr key={i}>
                  <td className="strong">{t.check}</td><td className="small">{t.scope}</td>
                  <td className="r tnum">{money(t.left)}<div className="xs muted">{t.left_label}</div></td>
                  <td className="r tnum">{money(t.right)}<div className="xs muted">{t.right_label}</div></td>
                  <td className="r tnum">{money(t.diff)}{!t.exact && <div className="xs muted">{rel.toFixed(1)}%</div>}</td>
                  <td>{t.exact ? (t.ok ? <Badge tone="good" icon="check">ties to the cent</Badge> : <Badge tone="crit" icon="alert">does not tie</Badge>)
                    : (t.ok ? <Badge tone="good" icon="check">within 5%</Badge> : <Badge tone="warn" icon="alert">investigate</Badge>)}</td>
                  <td><SourcesLink title={`${t.check}, ${t.scope}`} refs={t.refs ?? []} onOpen={onOpen} /></td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
      </Card>

      <Loadable state={ex} what="exceptions">{(rows) => {
        const shown = rows.filter((r) => !q || `${r.source} ${r.record_ref} ${r.issue} ${r.action_taken}`.toLowerCase().includes(q.toLowerCase()));
        const groups = new Map<string, ExceptionRow[]>();
        shown.forEach((r) => groups.set(SOURCE_GROUP(r.source), [...(groups.get(SOURCE_GROUP(r.source)) ?? []), r]));
        return (
          <Card title="Conflicts and exceptions" sub={`${rows.length} records the system could not resolve or chose to flag, grouped by where they came from`}
            actions={<input placeholder="Search exceptions" value={q} onChange={(e) => setQ(e.target.value)} />}>
            <div className="stack" style={{ gap: 8 }}>
              {[...groups.entries()].sort((a, b) => b[1].length - a[1].length).map(([g, list]) => {
                const low = list.filter((r) => r.confidence < 0.5).length;
                const isOpen = open === g || !!q;
                return (
                  <div key={g} className="record" style={{ padding: 0 }}>
                    <button className="rowlink" style={{ width: "100%", padding: "11px 14px", display: "flex", gap: 10, alignItems: "center" }} onClick={() => setOpen(isOpen && !q ? null : g)} aria-expanded={isOpen}>
                      <Icon name={isOpen ? "x" : "arrow"} size={12} />
                      <span>{g}</span>
                      <Badge tone="neutral">{list.length}</Badge>
                      {low > 0 && <Badge tone="warn">{low} low confidence</Badge>}
                    </button>
                    {isOpen && (
                      <div className="table-wrap">
                        <table className="t">
                          <thead><tr><th>Record</th><th>What was found</th><th>What the system did</th><th className="r">Conf.</th><th /></tr></thead>
                          <tbody>{list.map((e) => (
                            <tr key={e.id}>
                              <td className="small mono" style={{ maxWidth: 220, wordBreak: "break-all" }}>{e.record_ref}</td>
                              <td className="small">{e.issue}</td>
                              <td className="small muted">{e.action_taken}</td>
                              <td className="r"><Badge tone={e.confidence >= 0.8 ? "good" : e.confidence >= 0.5 ? "neutral" : "warn"}>{(e.confidence * 100).toFixed(0)}%</Badge></td>
                              <td><SourcesLink title={e.record_ref} refs={e.refs ?? []} onOpen={onOpen} /></td>
                            </tr>
                          ))}</tbody>
                        </table>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </Card>
        );
      }}</Loadable>

      <Loadable state={kpis} what="clients">{(d) => (
        <Card flush title="One record per client" sub="Agreement, the legal entity that signed it, and every ERP customer record it is invoiced as">
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Client</th><th>Contracting entity</th><th>Buildings</th><th>Invoiced as</th></tr></thead>
              <tbody>{d.clients.map((c) => (
                <tr key={c.name}>
                  <td className="strong">{c.name}</td>
                  <td className="small">{c.contractor} {c.entity_code ? <Badge tone="neutral">{c.entity_code}</Badge> : <Badge tone="warn">not an ERP entity</Badge>}</td>
                  <td className="small">{c.buildings.join(", ")}</td>
                  <td><span className="mono small">{c.erp_customers.join(", ")}</span></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </Card>
      )}</Loadable>
    </div>
  );
}
