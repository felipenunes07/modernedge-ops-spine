import { useState } from "react";
import { api, RunInfo } from "./api";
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
  const [view, setView] = useState<"checks" | "exceptions" | "clients">("checks");
  const [q, setQ] = useState("");
  const [group, setGroup] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const ties = [...(run?.ties ?? [])].sort((a,b) => Number(a.ok) - Number(b.ok) || Math.abs(Number(b.diff)) - Math.abs(Number(a.diff)));
  const failed = ties.filter(t => !t.ok);
  const first = failed[0];
  return (
    <div className="task-page quality-page">
      <PageHead title="Data quality" />
      <div className="report-spread">
        <section className="report-lead"><h2>Reconciliation checks</h2>
          <div className="lead-value">{ties.length ? ties.filter(t => t.ok).length : "—"} <small>{ties.length ? `of ${ties.length} passed` : "checks available"}</small></div>
          <p>{!ties.length ? "No reconciliation results available." : first ? `${failed.length} outside the allowed tolerance.` : "All reported checks passed."}</p>
        </section>
        <section className="quality-finding"><h2>{first ? "Largest failed check" : "Exceptions"}</h2>
          {first ? <><strong translate="no">{first.scope}</strong><p>{first.check} · {money(Math.abs(Number(first.diff)))} difference</p>
            <SourcesLink title={`${first.scope} · ${first.check}`} refs={first.refs} onOpen={onOpen} label="Inspect source records" /></> :
            <button className="report-link" onClick={() => setView("exceptions")}>Inspect flagged records <Icon name="arrow" size={14}/></button>}
        </section>
      </div>
      <nav className="analysis-nav" aria-label="Quality investigations">
        <button aria-pressed={view === "checks"} onClick={() => setView("checks")}>Reconciliation <b>{ties.length}</b></button>
        <button aria-pressed={view === "exceptions"} onClick={() => setView("exceptions")}>Exceptions {ex.data && <b>{ex.data.length}</b>}</button>
        <button aria-pressed={view === "clients"} onClick={() => setView("clients")}>Client identities {kpis.data && <b>{kpis.data.clients.length}</b>}</button>
      </nav>
      {view === "checks" && <Card flush className="task-register" title="Reconciliation register" sub="Failed checks appear first.">
        <div className="table-wrap">
          <table className="t">
            <thead><tr><th>Check</th><th>Scope</th><th className="r">Building figures</th><th className="r">Source total</th><th className="r">Difference</th><th>Result</th><th /></tr></thead>
            <tbody>{ties.map((t, i) => {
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
      </Card>}

      {view === "exceptions" && <Loadable state={ex} what="exceptions">{(rows) => {
        const sources = [...new Set(rows.map(r => SOURCE_GROUP(r.source)))].sort();
        const shown = rows.filter(r => (!group || SOURCE_GROUP(r.source) === group) && (!lowOnly || r.confidence < 0.5)
          && `${r.source} ${r.record_ref} ${r.issue} ${r.action_taken}`.toLowerCase().includes(q.trim().toLowerCase()))
          .sort((a,b) => a.confidence - b.confidence || a.id - b.id);
        return <Card flush className="task-register" title="Exception register" sub={`${shown.length} matching records · lowest confidence first`}>
          <div className="register-filters"><input placeholder="Search records or issues" aria-label="Search exceptions" value={q} onChange={e => setQ(e.target.value)}/>
            <select aria-label="Exception source" value={group} onChange={e => setGroup(e.target.value)}><option value="">All sources</option>{sources.map(g => <option key={g} value={g}>{g}</option>)}</select>
            <label><input type="checkbox" checked={lowOnly} onChange={e => setLowOnly(e.target.checked)}/> Below 50% confidence</label>
          </div>
          <div className="table-wrap"><table className="t"><thead><tr><th>Record / source</th><th>Issue</th><th>Action taken</th><th className="r">Confidence</th></tr></thead>
            <tbody>{shown.map(e => <tr key={e.id}>
              <td><button className="figure" onClick={() => onOpen(e.issue, e.refs?.length ? e.refs : [{source:"exception",ref:`${e.source}|${e.record_ref}|${e.issue}`.slice(0,400)}])}>{e.record_ref}</button><small className="cell-detail">{SOURCE_GROUP(e.source)}</small></td>
              <td>{e.issue}</td><td>{e.action_taken}</td><td className="r">{(e.confidence * 100).toFixed(0)}%</td>
            </tr>)}{!shown.length && <tr><td colSpan={4} className="empty">No exceptions match this selection.</td></tr>}</tbody>
          </table></div>
        </Card>;
      }}</Loadable>}
      {view === "clients" && <Loadable state={kpis} what="clients">{(d) => (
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
      )}</Loadable>}
    </div>
  );
}
