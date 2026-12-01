import { useState } from "react";
import { noticeHours, payrollOutcome } from "./Absences";
import { Absence, Coverage, Ref } from "./api";
import { Code, CODE_LABEL, Icon, money, money0, OpenRefs, PAID, pct, shortDate } from "./ui";

const n = (v: string | number | null | undefined) => Number(v ?? 0);

export type HeroStat = { label: string; value: string; sub: string; tone?: "crit" | "warn" | "good"; refs: Ref[]; title: string };

export function PortfolioHeader({ month, buildings, clients, stats, onOpen }: { month: string; buildings: number; clients: number; stats: HeroStat[]; onOpen: OpenRefs }) {
  return <>
    <header className="portfolio-banner">
      <div className="period-label"><span /> Service month · {month || "Unavailable"}</div>
      <h1>Portfolio overview</h1>
      <p>{buildings} buildings <i /> {clients} clients</p>
    </header>
    <div className="portfolio-metrics">
      {stats.map((s) => <button key={s.label} className={`portfolio-metric ${s.tone ?? ""}`} onClick={() => onOpen(s.title, s.refs)} title={`View sources for ${s.label}`}>
        <span className="metric-top">{s.label}<span className="source-icon"><Icon name="link" size={13}/></span></span>
        <strong>{s.value}</strong><small>{s.sub}</small>
      </button>)}
    </div>
  </>;
}

type Step = { n: number; title: string; value: string; detail: string; tone?: "good" | "warn" | "crit"; foot: React.ReactNode; onClick: () => void };

export function Pipeline({ absences, coverage, exceptions, go }: {
  absences: Absence[]; coverage: Coverage[]; exceptions: number;
  go: { absences: () => void; billing: () => void; review: () => void; quality: () => void };
}) {
  const chat = absences.filter((a) => a.source === "area_manager_chat").length;
  const phone = absences.length - chat;
  const written = absences.filter((a) => a.decision === "written");
  const outcomes = absences.map(payrollOutcome);
  const held = outcomes.filter(o => o.key === "held" || o.key === "deciding").length;
  const posted = outcomes.filter(o => o.key === "posted").length;
  const receipts = new Map<string, number>();
  for (const outcome of outcomes) {
    if (outcome.key === "posted" || outcome.key === "held" || outcome.key === "deciding") continue;
    receipts.set(outcome.label, (receipts.get(outcome.label) ?? 0) + 1);
  }
  const receiptSummary = [...receipts].map(([label, count]) => count + " " + label.toLowerCase()).join(" · ");
  const codes = new Map<string, number>();
  written.forEach((a) => a.code && codes.set(a.code, (codes.get(a.code) ?? 0) + 1));
  const open = coverage.filter((c) => c.status !== "CANCELLED");
  const filled = coverage.filter((c) => c.status === "FILLED");
  const billable = filled.filter((c) => c.billable !== null);
  const invoiced = billable.filter((c) => c.invoice_ref);
  const unbilled = billable.filter((c) => !c.invoice_ref);
  const unbilledAmt = unbilled.reduce((s, c) => s + n(c.billable), 0);
  const total = [...codes.values()].reduce((s, v) => s + v, 0) || 1;
  const order = [...codes.entries()].sort((a, b) => b[1] - a[1]);

  const steps: Step[] = [
    { n: 1, title: "Call-outs received", value: String(absences.length), detail: `${phone} by phone or voicemail, ${chat} in the managers' chat`,
      foot: <span className="pl-mini">{exceptions} data issues logged</span>, onClick: go.quality },
    { n: 2, title: "Coded by Article 14", value: `${order.length} codes`, detail: "Eligibility, then 4-hour notice, then balance, in date order",
      foot: <span className="pl-codes">{order.map(([c, k]) => <span key={c} title={`${c} ${CODE_LABEL[c] ?? ""}: ${k}`} className={`pl-code ${PAID.has(c) ? "paid" : c === "LTN" ? "late" : ""}`} style={{ flexGrow: k / total }} />)}</span>,
      onClick: go.absences },
    { n: 3, title: "Payroll readback", value: `${posted} posted`, detail: receiptSummary || "No additional payroll outcomes",
      tone: held ? "warn" : "good",
      foot: held ? <button className="pl-flag warn" onClick={(e) => { e.stopPropagation(); go.review(); }}><Icon name="clock" size={12} />{held} held for a person</button> : <span className="pl-mini good">nothing waiting</span>,
      onClick: go.absences },
    { n: 4, title: "Shifts covered", value: `${filled.length} / ${open.length}`, detail: `${pct(open.length ? filled.length / open.length : 0, 0)} of open shifts filled by a floater or overtime`,
      tone: filled.length < open.length ? "warn" : "good",
      foot: <span className="pl-meter"><span style={{ width: `${open.length ? (filled.length / open.length) * 100 : 0}%` }} /></span>, onClick: go.billing },
    { n: 5, title: "Billed to the client", value: `${invoiced.length} / ${billable.length}`, detail: "Cost-plus coverage on an invoice, with a backup note",
      tone: unbilled.length ? "crit" : "good",
      foot: unbilled.length ? <span className="pl-flag crit"><Icon name="alert" size={12} />{money0(unbilledAmt)} never invoiced</span> : <span className="pl-mini good">all invoiced</span>,
      onClick: go.billing },
  ];

  return (
    <section className="card pipeline-card">
      <div className="card-head">
        <div><h2>From a phone call to an invoice</h2><div className="sub">What happened to every call-out this month. Click a step to see its records.</div></div>
      </div>
      <ol className="pipeline">
        {steps.map((s) => (
          <li key={s.n} className={`pl-step ${s.tone ?? ""}`}>
            <button className="pl-body" onClick={s.onClick}>
              <span className="pl-n">{s.n}</span>
              <span className="pl-title">{s.title}</span>
              <span className="pl-value">{s.value}</span>
              <span className="pl-detail">{s.detail}</span>
            </button>
            <div className="pl-foot">{s.foot}</div>
          </li>
        ))}
      </ol>
    </section>
  );
}

export function DailyChart({ absences, onDay }: { absences: Absence[]; onDay: (date: string) => void }) {
  const dates = absences.map((a) => a.date).filter(Boolean) as string[];
  const period = dates.length ? [...dates].sort()[0].slice(0, 7) : "";
  const [y, m] = period.split("-").map(Number);
  const days: string[] = [];
  if (y) for (let d = new Date(y, m - 1, 1); d.getMonth() === m - 1; d.setDate(d.getDate() + 1)) {
    if (d.getDay() !== 0 && d.getDay() !== 6) days.push(`${period}-${String(d.getDate()).padStart(2, "0")}`);
  }
  const by = (d: string) => {
    const list = absences.filter((a) => a.date === d);
    const held = list.filter((a) => a.decision !== "written");
    const paid = list.filter((a) => a.decision === "written" && a.code && PAID.has(a.code));
    return { list, paid: paid.length, unpaid: list.length - held.length - paid.length, held: held.length };
  };
  const data = days.map((d) => ({ d, ...by(d) }));
  const max = Math.max(3, ...data.map((x) => x.list.length));
  const [hover, setHover] = useState<string | null>(null);
  const W = 100 / Math.max(1, data.length);
  const busiest = [...data].sort((a, b) => b.list.length - a.list.length)[0];
  return (
    <section className="card">
      <div className="card-head">
        <div><h2>Call-outs per working day</h2><div className="sub">{busiest ? <>Busiest day {shortDate(busiest.d)} with {busiest.list.length} people out. </> : null}Click a day for who and why.</div></div>
        <div className="legend"><span><i className="seg-margin" />Paid code</span><span><i className="seg-labor" />Unpaid code</span><span><i style={{ background: "var(--warn)" }} />Other decisions</span></div>
      </div>
      <div className="dchart" role="img" aria-label="Call-outs per working day">
        <div className="dchart-grid">{[...Array(max + 1)].map((_, i) => <span key={i} style={{ bottom: `${(i / max) * 100}%` }}><em>{i}</em></span>)}</div>
        <div className="dchart-bars">
          {data.map((x) => (
            <button key={x.d} className="dbar" style={{ width: `${W}%` }} onMouseEnter={() => setHover(x.d)} onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(x.d)} onBlur={() => setHover(null)} onClick={() => x.list.length && onDay(x.d)} aria-label={`${x.d}: ${x.list.length} out`}>
              <span className="dbar-stack" style={{ height: `${(x.list.length / max) * 100}%` }}>
                {x.held > 0 && <span style={{ flexGrow: x.held, background: "var(--warn)" }} />}
                {x.unpaid > 0 && <span className="seg-labor" style={{ flexGrow: x.unpaid }} />}
                {x.paid > 0 && <span className="seg-margin" style={{ flexGrow: x.paid }} />}
              </span>
              {hover === x.d && (
                <span className="tip" role="tooltip">
                  <b>{shortDate(x.d)}</b> · {x.list.length} out<br />
                  {x.list.slice(0, 6).map((a) => <span key={a.id} style={{ display: "block" }}>{a.employee_name ?? "unidentified"} · {a.code ?? "-"}{a.decision !== "written" ? " (held)" : ""}</span>)}
                </span>
              )}
            </button>
          ))}
        </div>
      </div>
      <div className="dchart-axis">{data.map((x) => <span key={x.d} style={{ width: `${W}%` }} className={new Date(`${x.d}T12:00`).getDay() === 1 ? "mon" : ""}>{Number(x.d.slice(8))}</span>)}</div>
    </section>
  );
}

export function pickFeatured(absences: Absence[], coverage: Coverage[]): { a: Absence; c?: Coverage } | null {
  const written = absences.filter((a) => a.decision === "written" && a.building && a.date);
  const covered = (a: Absence) => coverage.find((c) =>
    c.status === "FILLED" && c.reason === "CALLOUT" && c.invoice_ref &&
    c.building === a.building && c.date === a.date &&
    (c.posting_id === a.posting_id || (a.employee_id !== null && c.absent_employee_id === a.employee_id)));
  const best = written.find((a) => a.code === "SKP" && a.source === "area_manager_chat" && covered(a))
    ?? written.find((a) => covered(a)) ?? written[0];
  return best ? { a: best, c: covered(best) } : null;
}

export function Featured({ pick, onJourney }: { pick: { a: Absence; c?: Coverage }; onJourney: (id: number) => void }) {
  const { a, c } = pick;
  const h = noticeHours(a);
  const steps = [
    { k: "Message", v: a.source === "area_manager_chat" ? "Managers' chat" : "Reception log", s: a.received_at ? `${shortDate(a.received_at)} ${a.received_at.slice(11, 16)}` : "" },
    { k: "Rule", v: a.code ? <><Code code={a.code} /> {CODE_LABEL[a.code]}</> : "-", s: a.rule ?? "" },
    { k: "Payroll", v: a.submission_id ?? "-", s: payrollOutcome(a).label },
    ...(c ? [{ k: "Coverage", v: c.covering_name ?? "-", s: `${c.fill_type === "OT" ? "overtime" : "floater"} · ${c.posting_id}` },
      { k: "Invoice", v: c.billable === null ? "Unavailable" : money(c.billable), s: c.invoice_ref ?? "No matched invoice" }] : []),
  ];
  return (
    <section className="card featured">
      <div className="card-head">
        <div><div className="eyebrow">Follow one call-out end to end</div><h2>{a.employee_name} · {a.building}</h2><div className="sub">{shortDate(a.date)}, {a.shift?.toLowerCase()} shift</div></div>
        <button className="btn" onClick={() => onJourney(a.id)}>Open the full journey<Icon name="arrow" size={14} /></button>
      </div>
      <blockquote className="featured-quote">“{a.message}”</blockquote>
      <ol className="mini-flow">
        {steps.map((s, i) => (
          <li key={i}><span className="mf-k">{s.k}</span><span className="mf-v">{s.v}</span><span className="mf-s">{s.s}</span></li>
        ))}
      </ol>
      {h !== null && (
        <div className="featured-notice">
          <div className="small"><b>{h.toFixed(1)} hours</b> of notice before the {a.shift?.toLowerCase()} shift. Article 14.9 needs 4, so {h >= 4 ? "the notice rule is met" : "notice was below four hours"}.</div>
          <div className="notice-bar" style={{ height: 12 }}>
            <span className={`fill ${h < 4 ? "late" : ""}`} style={{ width: `${Math.min(100, Math.max(0, (h / 24) * 100))}%` }} />
            <span className="req" style={{ left: `${(4 / 24) * 100}%` }} />
          </div>
          <div className="xs muted" style={{ display: "flex", justifyContent: "space-between" }}><span>0 h</span><span>4 h required</span><span>24 h</span></div>
        </div>
      )}
      {c && <p className="small muted" style={{ marginTop: 10 }}>{c.covering_name} covered the shift on {c.fill_type === "OT" ? "overtime" : "a floater assignment"}; the cost-plus contract bills {money(c.billable)} on invoice {c.invoice_ref}, with a backup note in the contract's template.</p>}
    </section>
  );
}
