import { loadClose } from "./MonthEnd";
import { Card, money, OpenRefs, SourcesLink } from "./ui";
import { InfoAction } from "./MetricInfo";
import { Loadable, useLoad } from "./useLoad";

export function MonthlyFindings({onOpen}:{onOpen:OpenRefs}) {
  const state=useLoad(loadClose);
  return <Card title="What we found this month" actions={<a className="link small" href="#/close">Month close →</a>}>
    <Loadable state={state} what="monthly findings">{({items})=>{
      const gaps=items.filter(i=>i.kind==="Coverage billing"), held=items.filter(i=>i.kind==="Payroll review");
      const priced=gaps.every(i=>i.amount!=null);
      return <div className="month-findings">
        {gaps.length>0 && <article><a href="#/billing"><strong>{priced?money(gaps.reduce((s,i)=>s+Number(i.amount),0)):"Unpriced coverage"} awaiting invoice</strong></a>
          <p>{gaps.length} worked shifts across {new Set(gaps.map(i=>i.title)).size} buildings.</p>
          <InfoAction label="coverage awaiting invoice" onClick={()=>onOpen("Unbilled coverage",gaps.flatMap(i=>i.refs),{kind:"coverage",amount:priced?gaps.reduce((s,i)=>s+Number(i.amount),0):""})}/></article>}
        {items.filter(i=>["Roster correction","Payroll setup"].includes(i.kind)).map(i=><article key={i.key}>
          <a href="#/close"><strong>{i.kind}</strong></a><p>{i.title}</p><SourcesLink title={i.title} refs={i.refs} onOpen={onOpen}/></article>)}
        {held.length>0 && <article><a href="#/review"><strong>{held.length} payroll {held.length===1?"case needs":"cases need"} a decision</strong></a>
          <p>{held[0].detail}</p></article>}
        {!items.length && <p>No open findings in this month’s close checklist.</p>}
      </div>;
    }}</Loadable></Card>;
}
