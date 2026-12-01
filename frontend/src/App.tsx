import { Loadable, useLoad } from "./useLoad";
import { WorkspaceSearch } from "./WorkspaceSearch";
import { useEffect, useState } from "react";
import { Absences, AbsenceFilter } from "./Absences";
import { api, MetricProof, Ref } from "./api";
import { Billing } from "./Billing";
import { Buildings } from "./Buildings";
import { Chat } from "./Chat";
import { ScreenAssistant } from "./ScreenAssistant";
import { Journey } from "./Journey";
import { Overview } from "./Overview";
import { Quality } from "./Quality";
import { ReviewQueue } from "./ReviewQueue";
import { MonthEnd, readJson } from "./MonthEnd";
import { Execution } from "./Execution";
import { OperationalEvidence } from "./OperationalEvidence";
import { SourcePanel } from "./SourcePanel";
import { Icon } from "./ui";

type Page = "overview" | "buildings" | "absences" | "billing" | "review" | "ask" | "quality" | "runs" | "close";
type Route = { page: Page; arg?: string; filter?: AbsenceFilter };

const NAV: { page: Page; label: string; icon: string; group: string }[] = [
  { page: "overview", label: "Executive overview", icon: "overview", group: "Portfolio" },
  { page: "buildings", label: "Buildings", icon: "building", group: "Portfolio" },
  { page: "absences", label: "Absences and payroll", icon: "payroll", group: "Operations" },
  { page: "billing", label: "Coverage billing", icon: "billing", group: "Operations" },
  { page: "review", label: "Review queue", icon: "review", group: "Operations" },
  { page: "close", label: "Month close", icon: "review", group: "Operations" },
  { page: "ask", label: "Ask the data", icon: "chat", group: "Intelligence" },
  { page: "quality", label: "Data quality", icon: "quality", group: "Intelligence" },
  { page: "runs", label: "Run history", icon: "clock", group: "Intelligence" },
];

function parse(hash: string): Route {
  const [page, ...rest] = hash.replace(/^#\/?/, "").split("/");
  const p = (NAV.find((n) => n.page === page)?.page ?? "overview") as Page;
  const arg = rest.length ? decodeURIComponent(rest.join("/")) : undefined;
  if (p === "absences" && arg) {
    const [building, date, code] = arg.split("|");
    return { page: p, filter: { building: building || undefined, date: date || undefined, code: code || undefined } };
  }
  return { page: p, arg };
}

const href = (page: Page, arg?: string) => `#/${page}${arg ? `/${encodeURIComponent(arg)}` : ""}`;

function useTheme() {
  const [theme, setTheme] = useState<string | null>(() => {
    try { return localStorage.getItem("theme") === "dark" ? "dark" : "light"; } catch { return "light"; }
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
  const runState = useLoad(api.run);
  const run = runState.data;
  const identity = useLoad(() => readJson<{name:string}>("/api/workspace"));
  const workspace = identity.data?.name || "Operations";
  const [panel, setPanel] = useState<{ title: string; refs: Ref[]; proof?: MetricProof } | null>(null);
  const [journey, setJourney] = useState<number | null>(null);
  const theme = useTheme();
  const [searching,setSearching] = useState(false);
  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (!document.querySelector("dialog[open]") || document.querySelector(".workspace-search[open]")) setSearching(v => !v);
      }
    };
    window.addEventListener("keydown",shortcut);
    return () => window.removeEventListener("keydown",shortcut);
  }, []);

  useEffect(() => {
    const on = () => { setRoute(parse(location.hash)); setJourney(null); setPanel(null); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const open = (title: string, refs: Ref[], proof?: MetricProof) => setPanel({ title, proof, refs: [...new Map(refs.map(r => [JSON.stringify([r.source, r.ref]), r])).values()] });
  const go = {
    building: (name: string) => { location.hash = href("buildings", name); },
    absences: (f: AbsenceFilter) => { location.hash = href("absences", f.building || f.date || f.code ? [f.building ?? "", f.date ?? "", f.code ?? ""].join("|") : undefined); },
    journey: (id: number) => setJourney(id),
    review: () => { location.hash = href("review"); },
    billing: (building?: string) => { location.hash = href("billing", building); },
    quality: () => { location.hash = href("quality"); },
  };
  const [queueSize,setQueueSize] = useState<number | null>(null);
  const refreshQueue = () => { api.review().then(d => setQueueSize(d.absences.length), () => setQueueSize(null)); };
  useEffect(refreshQueue, []);
  useEffect(() => {
    const label = NAV.find(item => item.page === route.page)?.label;
    document.title = label + " · " + workspace;
  }, [route.page, workspace]);
  const held = queueSize ?? 0;
  const groups = [...new Set(NAV.map((n) => n.group))];

  return (
    <div className="shell studio-shell">
      <a className="skip-main" href="#main-workspace" onClick={e=>{e.preventDefault();document.getElementById("main-workspace")?.focus();}}>Skip to main content</a>
      <aside className="side">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true"><i/><i/><i/></span>
          <div><div className="brand-name" translate="no">{workspace}</div><div className="brand-sub">Operations intelligence</div></div>
        </div>
        <button className="nav-search" onClick={()=>setSearching(true)}><Icon name="search" size={15}/>Search workspace <kbd>Ctrl K</kbd></button>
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
          {run && <a className="period-status" href={href("quality")}><span>Reporting period</span><strong>{new Date(run.period+"-15T12:00").toLocaleDateString("en-US",{month:"long",year:"numeric"})}</strong>
            <small><i/>{run.summary.payroll_mode === "dry-run" ? "Payroll simulation" : `Payroll · ${run.summary.payroll_mode}`}</small></a>}
          <button className="btn ghost sm" onClick={theme.toggle}><Icon name={theme.dark ? "sun" : "moon"} size={14} />{theme.dark ? "Light theme" : "Dark theme"}</button>
        </div>
      </aside>

      <div style={{ minWidth: 0 }}>
        <header className="workspace-head">
          <div className="breadcrumb"><span className="desktop-brand">Workspace</span><span className="mobile-brand" translate="no">{workspace}</span><i>/</i><strong>{NAV.find(n => n.page === route.page)?.label}</strong></div>
          <nav className="mobile-navigation" aria-label="Main">
            <select aria-label="Open workspace page" value={route.page} onChange={e => { location.hash = href(e.target.value as Page); }}>
              {groups.map(group => <optgroup key={group} label={group}>
                {NAV.filter(item => item.group === group).map(item => <option key={item.page} value={item.page}>{item.label}</option>)}
              </optgroup>)}
            </select>
          </nav>
          <div className="head-tools"><button className="mobile-search" aria-label="Search workspace" onClick={()=>setSearching(true)}><Icon name="search"/></button>{route.page !== "ask" && <a className="ask-shortcut" href={href("ask")}><Icon name="spark" size={15}/> Ask the data</a>}</div>
        </header>
        <main id="main-workspace" className="main" tabIndex={-1}>
          {runState.error && route.page !== "quality" && <div className="card load-error" role="alert">
            <strong>Reporting period unavailable.</strong><span className="muted">{runState.error}</span>
            <button className="btn ghost sm" onClick={runState.reload}>Retry</button>
          </div>}
          {route.page === "overview" && <Overview slug={route.arg} run={run} onOpen={open} go={go} />}
          {route.page === "buildings" && <Buildings selected={route.arg ?? null} select={go.building} onOpen={open} onJourney={go.journey} />}
          {route.page === "absences" && <Absences run={run} key={JSON.stringify(route.filter ?? {})} initial={route.filter ?? {}} onOpen={open} onJourney={go.journey} />}
          {route.page === "billing" && <Billing key={route.arg ?? ""} initialSite={route.arg} onOpen={open} />}
          {route.page === "review" && <ReviewQueue run={run} initialId={route.arg ? Number(route.arg) : undefined} onDecision={refreshQueue} onOpen={open} onJourney={go.journey} />}
          {route.page === "ask" && <Chat key={route.arg} initialQuestion={route.arg} onOpen={open} run={run} />}
          {route.page === "close" && <MonthEnd onOpen={open} />}
          {route.page === "runs" && <Execution key={route.arg} initialTab={route.arg==="payroll"?"Payroll audit":"Inputs"} onFinish={runState.reload} />}
          {route.page === "quality" && <Loadable state={runState} what="reconciliation results">{period => <Quality run={period} onOpen={open} />}</Loadable>}
        </main>
      </div>

      {searching && <WorkspaceSearch pages={NAV} onClose={()=>setSearching(false)} onBuilding={go.building} onJourney={go.journey} onOpen={open}/>}
      {journey !== null && <Journey id={journey} onClose={() => setJourney(null)} onOpen={open} />}
      {panel?.proof?.kind === "operations" ? <OperationalEvidence proof={panel.proof} period={run?.period} onClose={() => setPanel(null)}/>
        : panel && <SourcePanel title={panel.title} refs={panel.refs} proof={panel.proof} period={run?.period} onClose={() => setPanel(null)} />}
      <ScreenAssistant page={route.page} label={NAV.find(item=>item.page===route.page)!.label} run={run} onOpen={open}/>
    </div>
  );
}
