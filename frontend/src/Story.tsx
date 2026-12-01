import { useState } from "react";
import { Absence, MetricProof, Ref } from "./api";
import { OpenRefs, PAID, shortDate } from "./ui";
import { InfoMark } from "./MetricInfo";

export type HeroStat = { label: string; value: string; sub: string; tone?: "crit" | "warn" | "good"; refs: Ref[]; proof?: MetricProof; title: string };

export function PortfolioHeader({ month, buildings, clients, stats, onOpen }: { month: string; buildings: number; clients: number; stats: HeroStat[]; onOpen: OpenRefs }) {
  return <>
    <header className="portfolio-banner">
      <div className="period-label"><span /> Service month · {month || "Unavailable"}</div>
      <h1>Portfolio overview</h1>
      <p>{buildings} buildings <i /> {clients} clients</p>
    </header>
    <div className="portfolio-metrics">
      {stats.map((s) => <button key={s.label} className={`portfolio-metric ${s.tone ?? ""}`} onClick={() => onOpen(s.title, s.refs, s.proof)} aria-haspopup="dialog" aria-label={`${s.label}, ${s.value}. View calculation, definition and sources`} title={`View sources for ${s.label}`}>
        <span className="metric-top">{s.label}<InfoMark/></span>
        <strong>{s.value}</strong><small>{s.sub}</small>
      </button>)}
    </div>
  </>;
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
