import { useState } from "react";
import { ScreenScope, useScreenScope, searchResults } from "./useScreenScope";
import { api, RunInfo, Tie, ExceptionRow } from "./api";
import { Badge, Card, Drawer, Icon, money, OpenRefs, PageHead, SourcesLink } from "./ui";
import { Loadable, useLoad } from "./useLoad";

const SOURCE_GROUP = (s: string) =>
  s.startsWith("reception") || s.startsWith("area_manager") ? "Call-out messages"
    : s.includes("INV_REG") || s.includes("AR_OPEN") || s.includes("GL_LABOR") || s.startsWith("finance") ? "Finance"
    : s.startsWith("dispatch") ? "Dispatch"
    : s.startsWith("time_attendance") || s.startsWith("ta_") ? "Time clock"
    : s.startsWith("payroll") ? "Payroll"
    : s.startsWith("hr_") || s.startsWith("personnel") || s.startsWith("labor_budget") ? "HR and budget"
    : s.endsWith(".pdf") ? "Contracts" : "Other";

function WageFinding({ check }: { check: Tie }) {
  if (check.exact || check.check !== "labor vs workforce") return null;
  const delta = Number(check.diff), estimate = Number(check.right);
  const percent = estimate ? ` (${(100 * Math.abs(delta / estimate)).toFixed(1)}%)` : "";
  return <p className="small">{delta === 0 ? "GL wages match the scheduled wage estimate." :
    <>GL wages are <strong>{money(Math.abs(delta))}{percent} {delta > 0 ? "above" : "below"}</strong> the scheduled wage estimate.</>}
    {" "}{check.wage_variance?.summary ?? (!check.ok ? "The records do not establish a cause for this difference." : "")}</p>;
}

export function Quality({ run, onOpen }: { run: RunInfo | null; onOpen: OpenRefs }) {
  const ex = useLoad(api.exceptions);
  const kpis = useLoad(api.kpis);
  const review = useLoad(api.review);
  const [view, setView] = useState<"checks" | "exceptions" | "clients">("checks");
  const [q, setQ] = useState("");
  const [group, setGroup] = useState("");
  const [check,setCheck] = useState<Tie | null>(null);
  const [issue,setIssue] = useState<ExceptionRow | null>(null);
  const [failedOnly,setFailedOnly] = useState(false);
  const [lowOnly, setLowOnly] = useState(false);
  const ties = [...(run?.ties ?? [])].sort((a,b) => Number(a.ok) - Number(b.ok) || Math.abs(Number(b.diff)) - Math.abs(Number(a.diff)));
  const failed = ties.filter(t => !t.ok);
  useScreenScope("quality", { tab: view, failed_only: view === "checks" ? failedOnly : undefined,
    visible_count: view === "checks" ? (failedOnly ? failed : ties).length : view === "clients" ? kpis.data?.clients.length : undefined,
    selected_check: check?.check, check_scope: check?.scope, check_passed: check?.ok, exception_id: issue?.id,
    source: issue?.source, record_ref: issue?.record_ref });
  const first = failed[0];
  const relatedCase = (e: ExceptionRow) => review.data?.absences.find(a => a.source === e.source && a.source_ref === e.record_ref);
  return (
    <div className="task-page quality-page">
      <PageHead title="Data quality" />
      <div className="report-spread quality-spread">
        <section className="report-lead"><h2>{first ? "Largest variance outside tolerance" : "Reconciliation checks"}</h2>
          {first ? <>
            <button className="lead-value" onClick={() => setCheck(first)}>{money(Math.abs(Number(first.diff)))} <Icon name="arrow" size={18}/></button>
            <p><strong translate="no">{first.scope}</strong> · {first.check}</p>
            <WageFinding check={first} />
            {first.wage_variance && <SourcesLink title={first.scope+" · transfer evidence"} refs={first.wage_variance.transfers.flatMap(t => t.refs)} onOpen={onOpen} label="Inspect transfer evidence" />}
            <span className="check-rule">{first.exact ? "Must tie to the cent" : "5% tolerance on estimated wages"}</span>
          </> : <><div className="lead-value">{ties.length ? ties.length : "—"}</div>
            <p>{ties.length ? "All reported checks passed." : "No reconciliation results available."}</p></>}
        </section>
        <section className="check-results"><h2>Reconciliation results</h2>
          <p><strong>{ties.filter(t => t.ok).length} of {ties.length}</strong> checks within tolerance</p>
          <div className="check-marks">{ties.map((t,index) => <button key={index} onClick={() => setCheck(t)}
            className={t.ok ? "pass" : "flag"} title={t.scope + " · " + t.check}
            aria-label={t.scope + ", " + t.check + ", " + (t.ok ? "passed" : "outside tolerance")}>
            <Icon name={t.ok ? "check" : "alert"} size={15}/>
          </button>)}</div>
          <span className="small muted">{failed.length} outside tolerance · {ties.filter(t => t.exact).length} exact tie-outs</span>
        </section>
      </div>
      <nav className="analysis-nav" aria-label="Quality investigations">
        <button aria-pressed={view === "checks"} onClick={() => setView("checks")}>Reconciliation <b>{ties.length}</b></button>
        <button aria-pressed={view === "exceptions"} onClick={() => setView("exceptions")}>Exceptions {ex.data && <b>{ex.data.length}</b>}</button>
        <button aria-pressed={view === "clients"} onClick={() => setView("clients")}>Client identities {kpis.data && <b>{kpis.data.clients.length}</b>}</button>
      </nav>
      {view === "checks" && <Card flush className="task-register" title="Reconciliation register" sub="Failed checks appear first." actions={<label className="check-filter"><input type="checkbox" checked={failedOnly} onChange={e=>setFailedOnly(e.target.checked)}/> Outside tolerance only</label>}>
        <div className="table-wrap">
          <table className="t">
            <thead><tr><th>Check</th><th>Scope</th><th className="r">Building figures</th><th className="r">Source total</th><th className="r">Difference</th><th>Result</th><th /></tr></thead>
            <tbody>{ties.filter(t=>!failedOnly || !t.ok).map((t, i) => {
              const rel = Number(t.right) ? (Number(t.diff) / Number(t.right)) * 100 : null;
              return (
                <tr key={i}>
                  <td><button className="text-action" onClick={()=>setCheck(t)}>{t.check}</button></td><td className="small">{t.scope}</td>
                  <td className="r tnum">{money(t.left)}<div className="xs muted">{t.left_label}</div></td>
                  <td className="r tnum">{money(t.right)}<div className="xs muted">{t.right_label}</div></td>
                  <td className="r tnum">{money(t.diff)}{!t.exact && <div className="xs muted">{rel === null ? "No reference total" : rel.toFixed(1)+"%"}</div>}</td>
                  <td>{t.exact ? (t.ok ? <Badge tone="good" icon="check">ties to the cent</Badge> : <Badge tone="crit" icon="alert">does not tie</Badge>)
                    : (t.ok ? <Badge tone="good" icon="check">within 5%</Badge> : <Badge tone="warn" icon="alert">investigate</Badge>)}</td>
                  <td><SourcesLink title={`${t.check}, ${t.scope}`} refs={t.refs ?? []} onOpen={onOpen} /></td>
                </tr>
              );
            })}{(!ties.length || (failedOnly && !failed.length)) && <tr><td className="empty" colSpan={7}>{!ties.length ? "No checks available." : "All checks are within tolerance."}</td></tr>}</tbody>
          </table>
        </div>
      </Card>}

      {view === "exceptions" && <Loadable state={ex} what="exceptions">{(rows) => {
        const sources = [...new Set(rows.map(r => SOURCE_GROUP(r.source)))].sort();
        const shown = rows.filter(r => (!group || SOURCE_GROUP(r.source) === group) && (!lowOnly || r.confidence < 0.5)
          && `${r.source} ${r.record_ref} ${r.issue} ${r.action_taken}`.toLowerCase().includes(q.trim().toLowerCase()))
          .sort((a,b) => Number(!!relatedCase(b)) - Number(!!relatedCase(a)) || a.confidence - b.confidence || a.id - b.id);
        return <Card flush className="task-register" title="Exception register" sub={`${shown.length} matching records · payroll holds first, then lowest confidence`}>
          <ScreenScope section="quality_exceptions" fields={{ source_group: group, below_50_percent: lowOnly,
            ...searchResults(q, shown, "matching_exception_ids", item => String(item.id)) }}/>
          <div className="register-filters"><input placeholder="Search records or issues" aria-label="Search exceptions" value={q} onChange={e => setQ(e.target.value)}/>
            <select aria-label="Exception source" value={group} onChange={e => setGroup(e.target.value)}><option value="">All sources</option>{sources.map(g => <option key={g} value={g}>{g}</option>)}</select>
            <label><input type="checkbox" checked={lowOnly} onChange={e => setLowOnly(e.target.checked)}/> Below 50% confidence</label>
          </div>
          <div className="table-wrap"><table className="t"><thead><tr><th>Record / source</th><th>Issue</th><th>Action taken</th><th className="r">Confidence</th></tr></thead>
            <tbody>{shown.map(e => <tr key={e.id}>
              <td><button className="figure" onClick={() => onOpen(e.issue, e.refs?.length ? e.refs : [{source:"exception",ref:`${e.source}|${e.record_ref}|${e.issue}`.slice(0,400)}])}>{e.record_ref}</button><small className="cell-detail">{SOURCE_GROUP(e.source)}</small></td>
              <td><button className="text-action" onClick={()=>setIssue(e)}>{e.issue}</button></td><td>{e.action_taken}{relatedCase(e) && <a className="pay-row-action" href={"#/review/" + relatedCase(e)!.id}>Open held payroll case <Icon name="arrow" size={12}/></a>}</td><td className="r">{(e.confidence * 100).toFixed(0)}%</td>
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
      {check && <Drawer onClose={()=>setCheck(null)} head={<><div className="eyebrow">Reconciliation detail</div><h2>{check.check} · {check.scope}</h2></>}>
        <div className="stack"><div className="recon-pair"><section><small>{check.left_label}</small><strong>{money(check.left)}</strong></section><section><small>{check.right_label}</small><strong>{money(check.right)}</strong></section></div>
          <dl className="investigation-fields"><dt>Reported difference</dt><dd>{money(check.diff)}</dd><dt>Acceptance rule</dt><dd>{check.exact ? "Amounts match to the cent" : "Within 5% of source total"}</dd><dt>Result</dt><dd>{check.ok ? "Passed" : "Outside tolerance"}</dd></dl>
          <WageFinding check={check}/>
          {check.wage_variance && <section className="stack">
            <h3>Approved transfers</h3>
            {check.wage_variance.transfers.map(t => <div key={JSON.stringify(t.refs)}>
              <p><b translate="no">{t.origin}</b> → <b translate="no">{t.destination}</b> · effective <time dateTime={t.effective}>{t.effective}</time></p>
              <p className="small">{t.origin} was {money(t.origin_difference)} above its scheduled estimate. {t.destination} was {money(Math.abs(Number(t.destination_difference)))} below.</p>
              <SourcesLink title={t.origin+" → "+t.destination+" · "+t.effective} refs={t.refs} onOpen={onOpen} label="Inspect transfer and roster"/>
            </div>)}
            <p className="small muted">The GL records weekly department totals. Confirming the employee’s posting would require the payroll allocation detail. Reported labor cost follows the GL.</p>
            <SourcesLink title={check.scope+" · weekly wages in both departments"} refs={check.wage_variance.ledger_refs} onOpen={onOpen} label="Compare weekly ledger records"/>
          </section>}
          <SourcesLink title={check.check+" · "+check.scope} refs={check.refs} onOpen={onOpen} label="Inspect contributing records"/>
        </div>
      </Drawer>}
      {issue && <Drawer onClose={()=>setIssue(null)} head={<><div className="eyebrow">Exception investigation</div><h2>{issue.issue}</h2></>}>
        <dl className="investigation-fields"><dt>Record</dt><dd translate="no">{issue.record_ref}</dd><dt>Source system</dt><dd>{issue.source}</dd><dt>Recorded confidence</dt><dd>{(issue.confidence*100).toFixed(0)}%</dd><dt>Effect on this run</dt><dd>{issue.action_taken}</dd></dl>
        {relatedCase(issue) && <p><a className="report-link" href={"#/review/" + relatedCase(issue)!.id}>Investigate held payroll case <Icon name="arrow" size={13}/></a></p>}
        <SourcesLink title={issue.issue} refs={issue.refs?.length ? issue.refs : [{source:"exception",ref:`${issue.source}|${issue.record_ref}|${issue.issue}`.slice(0,400)}]} onOpen={onOpen} label="Inspect evidence"/>
      </Drawer>}
    </div>
  );
}
