import { useEffect, useMemo, useState } from "react";
import { api, type CitedValue, type Ref, type SourceRecord } from "./api";
import type { OpenRefs } from "./ui";

const key = (r: Ref) => JSON.stringify([r.source,r.ref]);
const escape = (s: string) => s.replace(/[.*+?^$\{\}()|[\]\\]/g, "\\$&");
const moneyFields = ["amount","open_amount","billable","invoiced_amount","overtime_dollars","base_rate","rate"];

// Only an explicit verified record ID establishes attribution. A dollar figure also
// has to equal a stored monetary field on that record before it becomes a link.
export function useCitations(refs: Ref[], onOpen: OpenRefs, values?:CitedValue[]) {
  const citations = useMemo(() => {
    const distinct = [...new Map(refs.map(r=>[key(r),r])).values()];
    const counts = new Map<string,number>();
    distinct.forEach(r => counts.set(r.ref,(counts.get(r.ref) ?? 0)+1));
    const terms = new Map<string,Ref>();
    distinct.forEach(r => {
      terms.set(r.source + ":" + r.ref,r);
      if (counts.get(r.ref) === 1 && r.ref.length >= 3 && /\d/.test(r.ref) && /[^\d]/.test(r.ref)) terms.set(r.ref,r);
    });
    const pattern = [...terms.keys()].sort((a,b)=>b.length-a.length).map(escape).join("|");
    return { distinct,terms,regex:pattern ? new RegExp("(?<![\\w/#-])(?:" + pattern + ")(?![\\w/#-])","g") : null };
  },[refs]);
  const [records,setRecords] = useState<SourceRecord[]>([]);
  useEffect(()=>{
    let active = true;
    setRecords([]);
    async function read() {
      const result: SourceRecord[] = [];
      for (let i=0; i<citations.distinct.length && active; i+=500) result.push(...await api.sources(citations.distinct.slice(i,i+500)));
      if (active) setRecords(result);
    }
    read().catch(()=>{}); // Verified record-ID links still work when monetary fields are unavailable.
    return ()=>{active=false};
  },[citations]);
  const amounts = useMemo(()=>new Map(records.map(r => [key(r),new Set(moneyFields.flatMap(field => {
    const v = r.data[field];
    if ((typeof v !== "number" && typeof v !== "string") || String(v).trim() === "" || !Number.isFinite(Number(v))) return [];
    return [Math.round(Number(v)*100)];
  }))])),[records]);

  return (text: string, context: string) => {
    if (!citations.regex) return text;
    const ids = Array.from(context.matchAll(citations.regex), match=>citations.terms.get(match[0])!);
    const scoped = [...new Map(ids.map(ref=>[key(ref),ref])).values()];
    const record = scoped.length === 1 ? scoped[0] : undefined;
    const ranges = Array.from(text.matchAll(citations.regex), match=>({start:match.index!,end:match.index!+match[0].length,refs:[citations.terms.get(match[0])!]}));
    for(const claim of values ?? []) {
      if (claim.context!==context || !claim.text || !claim.refs.length || !claim.refs.every(ref=>citations.terms.has(ref.source+":"+ref.ref))) continue;
      const start=text.indexOf(claim.text), end=start+claim.text.length;
      if(start>=0 && !ranges.some(r=>start<r.end && end>r.start)) ranges.push({start,end,refs:claim.refs});
    }
    if (record && !/[.!?]\s+[A-Z]/.test(context)) {
      for (const match of text.matchAll(/(?:-\$|\$-?)\s*\d[\d,]*(?:\.\d{1,2})?(?![\d.])/g)) {
        const value = Number(match[0].replace(/[$,\s]/g,"")), start=match.index!, end=start+match[0].length;
        if (amounts.get(key(record))?.has(Math.round(value*100)) && !ranges.some(r=>start<r.end && end>r.start))
          ranges.push({start,end,refs:[record]});
      }
    }
    if (!ranges.length) return text;
    const result = []; let cursor=0;
    for(const hit of ranges.sort((a,b)=>a.start-b.start)) {
      result.push(text.slice(cursor,hit.start));
      result.push(<button type="button" className="answer-inline-source" key={hit.start}
        aria-label={"Inspect " + (hit.refs.length===1?hit.refs[0].source+" "+hit.refs[0].ref:hit.refs.length+" records") + " for " + text.slice(hit.start,hit.end)}
        onClick={()=>onOpen(hit.refs.length===1?"Cited record · "+hit.refs[0].ref:"Contributing records · "+text.slice(hit.start,hit.end),hit.refs)}>{text.slice(hit.start,hit.end)}</button>);
      cursor=hit.end;
    }
    return [...result,text.slice(cursor)];
  };
}
