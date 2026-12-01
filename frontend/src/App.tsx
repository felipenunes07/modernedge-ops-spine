import { useEffect, useState } from "react";
import { Absences, AbsenceFilter } from "./Absences";
import { api, Ref, RunInfo } from "./api";
import { Billing } from "./Billing";
import { Buildings } from "./Buildings";
import { Chat } from "./Chat";
import { Journey } from "./Journey";
import { Overview } from "./Overview";
import { Quality } from "./Quality";
import { ReviewQueue } from "./ReviewQueue";
import { SourcePanel } from "./SourcePanel";
import { Icon } from "./ui";

type Page = "overview" | "buildings" | "absences" | "billing" | "review" | "ask" | "quality";
type Route = { page: Page; arg?: string; filter?: AbsenceFilter };

const NAV: { page: Page; label: string; icon: string; group: string }[] = [
  { page: "overview", label: "Overview", icon: "overview", group: "Operations" },
  { page: "buildings", label: "Buildings", icon: "building", group: "Operations" },
  { page: "absences", label: "Absences and payroll", icon: "payroll", group: "Operations" },
  { page: "billing", label: "Coverage billing", icon: "billing", group: "Finance" },
  { page: "review", label: "Review queue", icon: "review", group: "Control" },
  { page: "ask", label: "Ask the data", icon: "chat", group: "Control" },
  { page: "quality", label: "Data quality", icon: "quality", group: "Control" },
];

function parse(hash: string): Route {
  const [page, ...rest] = hash.replace(/^#\/?/, "").split("/");
  const p = (NAV.find((n) => n.page === page)?.page ?? "overview") as Page;
  const arg = rest.length ? decodeURIComponent(rest.join("/")) : undefined;
  if (p === "absences" && arg) {
    const [building, date] = arg.split("|");
    return { page: p, filter: { building: building || undefined, date: date || undefined } };
  }
  return { page: p, arg };
}

const href = (page: Page, arg?: string) => `#/${page}${arg ? `/${encodeURIComponent(arg)}` : ""}`;

function useTheme() {
  const [theme, setTheme] = useState<string | null>(() => {
    try { return localStorage.getItem("theme"); } catch { return null; }
  });
  useEffect(() => {
    if (theme) document.documentElement.setAttribute("data-theme", theme);
    else document.documentElement.removeAttribute("data-theme");
    try { if (theme) localStorage.setItem("theme", theme); } catch { /* storage unavailable */ }
  }, [theme]);
  const dark = theme ? theme === "dark" : window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  return { dark, toggle: () => setTheme(dark ? "light" : "dark") };
}

export default function App() {
  const [route, setRoute] = useState<Route>(() => parse(location.hash));
  const [run, setRun] = useState<RunInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [panel, setPanel] = useState<{ title: string; refs: Ref[] } | null>(null);
  const [journey, setJourney] = useState<number | null>(null);
  const theme = useTheme();

  useEffect(() => {
    const on = () => { setRoute(parse(location.hash)); setJourney(null); setPanel(null); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => { api.run().then(setRun, (e) => setError(String(e))); }, []);

  const open = (title: string, refs: Ref[]) => setPanel({ title, refs: [...new Map(refs.map(r => [JSON.stringify([r.source, r.ref]), r])).values()] });
  const go = {
    building: (name: string) => { location.hash = href("buildings", name); },
    absences: (f: AbsenceFilter) => { location.hash = href("absences", f.building || f.date ? `${f.building ?? ""}|${f.date ?? ""}` : undefined); },
    journey: (id: number) => setJourney(id),
    review: () => { location.hash = href("review"); },
    billing: () => { location.hash = href("billing"); },
    quality: () => { location.hash = href("quality"); },
  };
  const held = run?.summary.held ?? 0;
  const groups = [...new Set(NAV.map((n) => n.group))];

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true"><i/><i/><i/></span>
          <div><div className="brand-name">Operations</div><div className="brand-sub">Building services</div></div>
        </div>
        <nav className="nav" aria-label="Main">
          {groups.map((g) => (
            <div key={g}>
              <div className="nav-label">{g}</div>
              {NAV.filter((n) => n.group === g).map((n) => (
                <a key={n.page} href={href(n.page)} className={route.page === n.page ? "on" : ""} aria-current={route.page === n.page ? "page" : undefined}>
                  <Icon name={n.icon} />{n.label}
                  {n.page === "review" && held > 0 && <span className="badge-count">{held}</span>}
                </a>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          {run && (
            <div className="trust" aria-label="Data status">
              <span className="strong" style={{ color: "var(--ink)" }}>Period {run.period}</span>
              <span className={run.summary.ties_ok ? "good" : "crit"}><Icon name={run.summary.ties_ok ? "check" : "alert"} size={13} />{run.summary.ties_ok ? "Revenue and labor tie" : "Tie-out failed"}</span>



              {run.summary.payroll_mode === "dry-run" && <span className="warn"><Icon name="alert" size={13} />Payroll in dry-run</span>}
              <span className="xs faint">Run finished {new Date(run.finished_at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</span>
            </div>
          )}
          <button className="btn ghost sm" onClick={theme.toggle}><Icon name={theme.dark ? "sun" : "moon"} size={14} />{theme.dark ? "Light theme" : "Dark theme"}</button>
        </div>
      </aside>

      <div style={{ minWidth: 0 }}>
        <header className="workspace-head">
          <div className="breadcrumb"><span className="desktop-brand">Workspace</span><span className="mobile-brand">Operations</span><i>/</i><strong>{NAV.find(n => n.page === route.page)?.label}</strong></div>
          {route.page !== "ask" && <a className="ask-shortcut" href={href("ask")}><Icon name="spark" size={15}/> Ask the data</a>}
        </header>
        <nav className="topbar-mobile" aria-label="Main">
          {NAV.map((n) => <a key={n.page} href={href(n.page)} aria-current={route.page === n.page ? "page" : undefined} className={route.page === n.page ? "on" : ""}>{n.label}</a>)}
        </nav>
        <main className="main">
          {error && (
            <div className="card load-error" role="alert" style={{ marginBottom: 16 }}>
              <strong>The API did not answer.</strong><span className="muted">{error}</span>
              <span className="small muted">Start the stack with docker compose up (or the API on port 8000 in development), then reload.</span>
            </div>
          )}
          {route.page === "overview" && <Overview run={run} onOpen={open} go={go} />}
          {route.page === "buildings" && <Buildings selected={route.arg ?? null} select={go.building} onOpen={open} onJourney={go.journey} />}
          {route.page === "absences" && <Absences key={JSON.stringify(route.filter ?? {})} initial={route.filter ?? {}} onOpen={open} onJourney={go.journey} />}
          {route.page === "billing" && <Billing onOpen={open} />}
          {route.page === "review" && <ReviewQueue onOpen={open} onJourney={go.journey} />}
          {route.page === "ask" && <Chat onOpen={open} run={run} />}
          {route.page === "quality" && <Quality run={run} onOpen={open} />}
        </main>
      </div>

      {journey !== null && <Journey id={journey} onClose={() => setJourney(null)} onOpen={open} />}
      {panel && <SourcePanel title={panel.title} refs={panel.refs} onClose={() => setPanel(null)} />}
    </div>
  );
}
