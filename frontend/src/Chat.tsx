import { ReactNode, useEffect, useRef, useState } from "react";
import { api, ArBucket, ChatAnswer, ChatScreen, CitedValue, KpiRow, Ref, RunInfo, ScreenLookup } from "./api";
import { useCitations } from "./AnswerCitations";
import { sourceLabel } from "./SourcePanel";
import { useLoad } from "./useLoad";
import { Badge, Icon, money, OpenRefs, PageHead, pct } from "./ui";
import "./evidence.css";

type Turn = { question: string; request: string; screen?: ChatScreen; lookup?:ScreenLookup; answer?: ChatAnswer; error?: string; parent?: number };
type Prompt = { icon: string; topic: string; question: string; context: string };

const bucketNames: Record<string, string> = {
  current: "current", "1_30": "1–30 days past due", "31_60": "31–60 days past due",
  "61_90": "61–90 days past due", over_90: "over 90 days past due",
};

function investigations(rows: KpiRow[], aging: ArBucket[]) {
  const prompts: Prompt[] = [];
  const attendance = [...rows].filter(row => row.figures.scheduled_shifts > 0 && Number.isFinite(Number(row.figures.callout_rate)))
    .sort((a, b) => Number(b.figures.callout_rate) - Number(a.figures.callout_rate))[0];
  if (attendance) prompts.push({ icon: "clock", topic: "Attendance", context: `${pct(attendance.figures.callout_rate)} call-out rate`,
    question: `How many shifts at ${attendance.building} had a call-out, and how many were filled?` });
  const unbilled = [...rows].filter(row => row.figures.unbilled_coverage_count > 0)
    .sort((a, b) => Number(b.figures.unbilled_coverage_dollars) - Number(a.figures.unbilled_coverage_dollars))[0];
  if (unbilled) prompts.push({ icon: "billing", topic: "Coverage billing", context: `${unbilled.figures.unbilled_coverage_count} unbilled shift${unbilled.figures.unbilled_coverage_count === 1 ? "" : "s"}`,
    question: `Which shifts at ${unbilled.building} account for its unbilled coverage? Show the dates and amounts in a table.` });
  const staffing = [...rows].sort((a, b) => a.figures.headcount_variance - b.figures.headcount_variance)[0];
  if (staffing) prompts.push({ icon: "building", topic: "Staffing", context: `${staffing.figures.active_headcount} active · ${staffing.figures.contracted_headcount} contracted`,
    question: `How does active headcount at ${staffing.building} compare with its contract?` });
  const receivables = [...aging].reverse().find(bucket => bucket.refs.length && bucketNames[bucket.bucket]);
  if (receivables) prompts.push({ icon: "doc", topic: "Receivables", context: `${money(receivables.open_amount)} · ${bucketNames[receivables.bucket]}`,
    question: `Which documents make up the accounts receivable balance classified as ${bucketNames[receivables.bucket]}? List the customer, document and open amount.` });
  prompts.push({icon:"info",topic:"Data limitations",context:"Executive compensation",question:"What is the CEO’s salary, and do the records contain a source for it?"});
  return prompts;
}

function formatted(text: string, mark: (text: string, context: string)=>ReactNode, context: string) {
  return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{mark(part.slice(2, -2), context)}</strong>;
    if (part.startsWith("`") && part.endsWith("`")) return <code key={i}>{mark(part.slice(1, -1), context)}</code>;
    return mark(part, context);
  });
}

function cells(line: string) {
  return line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, "|"));
}

function tableStart(lines: string[], i: number) {
  if (!lines[i]?.includes("|") || !lines[i + 1]?.includes("|")) return false;
  const headings = cells(lines[i]);
  const divider = cells(lines[i + 1]);
  return headings.length > 1 && headings.length === divider.length && divider.every(cell => /^:?-{3,}:?$/.test(cell));
}

const bullet = /^\s*([-*•]|\d+[.)])\s+(.+)$/;
const heading = /^#{1,6}\s+(.+)$/;

function AnswerText({ text, citations, values, onOpen }: { text: string; citations: Ref[]; values?:CitedValue[]; onOpen: OpenRefs }) {
  const mark = useCitations(citations, onOpen,values);
  const inline = (value: string, context = value) => formatted(value,mark,context);
  const lines = text.trim().split(/\r?\n/);
  const blocks: ReactNode[] = [];
  for (let i = 0; i < lines.length;) {
    const start = i;
    const line = lines[i].trim();
    if (!line) { i++; continue; }
    if (tableStart(lines, i)) {
      const headings = cells(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && cells(lines[i]).length === headings.length) rows.push(cells(lines[i++]));
      blocks.push(<div className="answer-table" key={start} tabIndex={0} role="region" aria-label="Answer table"><table>
        <thead><tr>{headings.map((cell, j) => <th key={j} scope="col">{inline(cell)}</th>)}</tr></thead>
        <tbody>{rows.map((row, j) => <tr key={j}>{row.map((cell, k) => <td key={k}>{inline(cell,row.join(" | "))}</td>)}</tr>)}</tbody>
      </table></div>);
    } else if (bullet.test(line)) {
      const ordered = /^\d/.test(line);
      const items = [];
      while (i < lines.length) {
        const matched = bullet.exec(lines[i]);
        if (!matched || ordered !== /^\d/.test(matched[1])) break;
        items.push(<li key={i}>{inline(matched[2])}</li>); i++;
      }
      blocks.push(ordered ? <ol key={start} start={parseInt(line, 10)}>{items}</ol> : <ul key={start}>{items}</ul>);
    } else if (heading.test(line)) {
      blocks.push(<h3 key={start}>{inline(line.replace(heading, "$1"))}</h3>); i++;
    } else {
      const paragraph = [line]; i++;
      while (i < lines.length && lines[i].trim() && !bullet.test(lines[i]) && !heading.test(lines[i].trim()) && !tableStart(lines, i)) paragraph.push(lines[i++].trim());
      blocks.push(<p key={start}>{paragraph.map((text, index) =>
        <span key={index}>{index > 0 && "\n"}{inline(text)}</span>)}</p>);
    }
  }
  return <div className="answer-prose">{blocks}</div>;
}

export function Chat({ onOpen, run, initialQuestion = "", screen, suggested, lookup, draftVersion = 0 }: {
  onOpen: OpenRefs; run: RunInfo | null; initialQuestion?: string; screen?:ChatScreen; suggested?:string; lookup?:ScreenLookup; draftVersion?:number;
}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState(initialQuestion.slice(0,2000));
  const [replyTo, setReplyTo] = useState<number>();
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const tail = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!initialQuestion) return;
    setReplyTo(undefined); setQ(initialQuestion.slice(0,2000));
    input.current?.focus();
  },[initialQuestion,draftVersion]);
  const portfolio = useLoad(screen ? async()=>null : api.kpis);
  const prompts = portfolio.data ? investigations(portfolio.data.buildings, portfolio.data.ar_aging) : [];
  useEffect(() => {
    if (!turns.length || !tail.current) return;
    if (screen) { const log=tail.current.parentElement; if(log) log.scrollTop=log.scrollHeight; }
    else tail.current.scrollIntoView({ block: "nearest" });
  }, [turns]);

  async function submit(question: string, retryIndex?: number) {
    const text = question.trim();
    if (!text || busyRef.current) return;
    const previous = replyTo === undefined ? undefined : turns[replyTo];
    const requestScreen = retryIndex !== undefined ? turns[retryIndex].screen : previous?.screen ?? screen;
    const action = retryIndex !== undefined ? turns[retryIndex].lookup : !previous && text===suggested ? lookup : undefined;
    let request = text;
    if (retryIndex !== undefined) request = turns[retryIndex].request;
    else if (previous?.answer?.answerable) {
      const context = `\n\nEarlier question: ${previous.question.slice(0, 320)}\nEarlier answer: ${previous.answer.answer}`;
      request = (text + context).slice(0, 2000);
    }
    const index = retryIndex ?? turns.length;
    busyRef.current = true; setBusy(true);
    if (retryIndex === undefined) {
      setTurns(current => [...current, { question: text, request, screen:requestScreen, lookup:action, parent: replyTo }]);
      setQ(""); setReplyTo(undefined);
    } else setTurns(current => current.map((turn, i) => i === index ? { ...turn, error: undefined, answer: undefined } : turn));
    try {
      const answer = await api.chat(request,requestScreen,action);
      if (!answer.answer?.trim() || !Array.isArray(answer.citations) || !Array.isArray(answer.rejected_citations) || !Array.isArray(answer.queries)
        || (answer.answerable && (!answer.citations.length || answer.rejected_citations.length))) throw new Error("The response did not include a verified answer.");
      setTurns(current => current.map((turn, i) => i === index ? { ...turn, answer } : turn));
    } catch (reason) {
      setTurns(current => current.map((turn, i) => i === index ? { ...turn, error: reason instanceof Error ? reason.message : String(reason) } : turn));
    } finally { busyRef.current = false; setBusy(false); }
  }

  function editQuestion(text: string, parent?: number) {
    setReplyTo(parent); setQ(text);
    requestAnimationFrame(() => input.current?.focus());
  }

  const composer = <div className="analytics-composer">
    {screen && turns.length>0 && !busy && replyTo===undefined && !q && suggested && turns.at(-1)?.screen?.page!==screen.page &&
      <button type="button" className="link small screen-next-question" onClick={()=>editQuestion(suggested)}>{suggested}</button>}
    {replyTo !== undefined && <div className="reply-context"><span>Following up {turns[replyTo].screen && "in "+turns[replyTo].screen?.page+" "}on <b>{turns[replyTo].question}</b></span>
      <button className="link small" aria-label="Remove follow-up context" onClick={() => setReplyTo(undefined)}><Icon name="x" size={14} /></button></div>}
    <form className="ask-bar" onSubmit={event => { event.preventDefault(); submit(q); }}>
      <input ref={input} value={q} onChange={event => setQ(event.target.value)} maxLength={replyTo === undefined ? 2000 : 1350}
        placeholder={replyTo === undefined ? (screen?"Ask about this screen…":"Ask about the portfolio…") : "Ask a follow-up…"} aria-label={screen?"Question about this screen":"Question"} />
      <button className="btn" type="submit" aria-label={screen?"Send question":undefined} disabled={busy || !q.trim()}>{screen?"Send":"Ask"} <Icon name="arrow" size={14} /></button>
    </form>
  </div>;

  return <div className={screen?"screen-chat":"task-page chat-workspace evidence-workspace"}>
    {!screen && <><PageHead title="Ask the data">Investigate staffing, billing and receivables using the records from this service period.</PageHead>
    <div className="chat-scope"><span>Service period <b translate="no">{run?.period ?? "Unavailable"}</b></span>
      {portfolio.data && <span>{portfolio.data.buildings.length} building{portfolio.data.buildings.length === 1 ? "" : "s"}</span>}</div></>}
    {!turns.length && screen && <>{suggested && <div className="screen-starter"><button type="button" onClick={()=>editQuestion(suggested)}>
      {suggested}<Icon name="arrow" size={14}/></button></div>}{composer}</>}
    {!turns.length && !screen && <>{composer}
      <section className="investigations analytics-investigations"><h2>Questions to investigate</h2>
        {portfolio.error ? <div className="analytics-status" role="alert"><span>Portfolio questions could not be loaded.</span><button className="link small" onClick={portfolio.reload}>Retry</button></div>
        : portfolio.loading ? <p className="small muted" role="status">Loading portfolio figures…</p>
        : !prompts.length ? <p className="small muted">No building figures or open receivables are available for suggested questions.</p>
        : <div className="investigation-list analytics-prompts">{prompts.map(prompt =>
          <button className="suggest analytics-prompt" key={prompt.topic} onClick={() => submit(prompt.question)}>
            <span className="suggest-title"><Icon name={prompt.icon} />{prompt.topic}</span>
            <span className="prompt-question">{prompt.question}</span><span className="prompt-context">{prompt.context}</span><span className="prompt-arrow"><Icon name="arrow" size={14} /></span>
          </button>)}</div>}
      </section></>}
    {turns.length > 0 && <><div className="chat-log" role="log" aria-label="Conversation" aria-live="polite">
      {turns.map((turn, i) => {
        const answer = turn.answer;
        const sources = answer ? [...new Map(answer.citations.map(ref => [JSON.stringify([ref.source, ref.ref]), ref])).values()] : [];
        const serviceUnavailable = answer && !answer.answerable && /ANTHROPIC_API_KEY|could not be reached|could not be validated/i.test(answer.answer);
        return <article key={i} className="analytics-turn">
          <div className="bubble-q">{turn.screen && <small>{turn.screen.page}</small>}{turn.parent !== undefined && <small>Follow-up</small>}{turn.question}</div>
          <div className="bubble-a analytics-answer">
            {!answer && !turn.error && <div className="analytics-status" role="status"><Icon name="clock" />Querying the records…</div>}
            {turn.error && <div className="analytics-problem" role="alert"><strong>Could not complete this question.</strong><p>{turn.error}</p>
              <button className="btn ghost sm" disabled={busy} onClick={() => submit(turn.question, i)}>Retry question</button></div>}
            {answer && <>
              {answer.answerable ? <div className="answer-label"><Icon name={answer.method==="record_lookup"?"doc":"chat"} size={15} />{answer.method==="record_lookup"?"From the records":"Answer"}</div>
              : <Badge tone="warn" icon="info">{serviceUnavailable ? "Answer service unavailable" : "The data cannot answer this"}</Badge>}
              <AnswerText text={answer.answer} citations={answer.citations} values={answer.verified_values} onOpen={onOpen} />
              {sources.length > 0 && <section className="answer-evidence">
                <div className="answer-evidence-heading"><h3>Cited records</h3><button className="link small" onClick={() => onOpen(turn.question, sources)}><Icon name="link" size={12} />View all {sources.length}</button></div>
                <div className="citation-list">{sources.map(ref => <button key={JSON.stringify([ref.source, ref.ref])} className="citation"
                  onClick={() => onOpen(turn.question, [ref])}><Icon name="doc" size={12} /><span>{sourceLabel(ref.source)}</span><b translate="no">{ref.ref}</b></button>)}</div>
              </section>}
              {answer.rejected_citations.length > 0 && <p className="xs warn">{answer.rejected_citations.length} unverified reference{answer.rejected_citations.length === 1 ? " was" : "s were"} excluded.</p>}
              {answer.queries.length > 0 && <details className="answer-queries"><summary>{answer.queries.length} read-only quer{answer.queries.length === 1 ? "y" : "ies"} run</summary>
                {answer.queries.map((query, j) => <pre key={j} className="json" translate="no">{query}</pre>)}</details>}
              <div className="answer-actions">
                {answer.answerable ? <button className="link small" disabled={busy} onClick={() => editQuestion("", i)}>Ask a follow-up <Icon name="arrow" size={12} /></button>
                : <button className="link small" disabled={busy} onClick={() => editQuestion(turn.question, turn.parent)}>Edit question</button>}
                {serviceUnavailable && <button className="link small" disabled={busy} onClick={() => submit(turn.question, i)}>Retry question</button>}
              </div>
            </>}
          </div>
        </article>;
      })}
      <div ref={tail} />
    </div>{composer}</>}
  </div>;
}
