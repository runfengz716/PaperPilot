import React, {useState} from "react";
import {Download} from "lucide-react";
import {MAX_COMPARE, shortlist, ris} from "./literature.mjs";

export function useComparison(runId, entries) {
  const key="paperpilot:compare:"+runId;
  const [ids,setIds]=useState(()=>{
    try { return shortlist(JSON.parse(localStorage.getItem(key)),entries) }
    catch { return [] }
  });
  const [temporary,setTemporary]=useState(false);
  const chosen=shortlist(ids,entries);
  function change(next) {
    setIds(next);
    try {
      localStorage.setItem(key,JSON.stringify(next));
      setTemporary(false);
    } catch { setTemporary(true) }
  }
  function pick(id) {
    if (!entries.has(id)) return null;
    const active=chosen.includes(id);
    return <button className="pp-pick" aria-pressed={active} aria-label={"对照 "+id}
      disabled={!active && chosen.length>=MAX_COMPARE}
      onClick={()=>change(active?chosen.filter(x=>x!==id):[...chosen,id])}>
      {active?"已选":"＋ 对照"}
    </button>
  }
  return {records:chosen.map(id=>entries.get(id)),change,temporary,pick,runId};
}

function download(runId,records) {
  const objectURL=URL.createObjectURL(new Blob([ris(records)],{type:"application/x-research-info-systems;charset=utf-8"}));
  const a=document.createElement("a");
  a.href=objectURL;
  a.download="PaperPilot-"+runId+".ris";
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(()=>URL.revokeObjectURL(objectURL),30000);
}

const rows=[
  ["阅读范围",({card:c})=>(c.window==="baseline"?"对照期":"本期")+" · "+(c.ai?"AI 解读":"本地提取")+" · "+({abstract:"摘要",excerpt:"正文节选",full:"全文"}[c.depth]||"深度未知")],
  ["原文摘录",({card})=>card.quote && <><strong>{card.location||"位置未记录"}</strong><br/>{card.quote}</>],
  ["方法",({card})=>card.method],
  ["作者报告的结果",({card})=>card.result],
  ["局限与缺口",({card})=>card.limitation],
  ["核对来源",({card,ref,pinned})=><a target="_blank" rel="noreferrer" href={card.url}>{ref} ↗{!pinned&&" · 版本未锁定"}</a>]
];

export default function Compare({selection,show,browse}) {
  const {records,change,temporary,runId}=selection;
  if (!records.length) return <div className="pp-flex">
    <p>从解读、评分或论文列表选取最多 {MAX_COMPARE} 篇，对照证据并导出文献。待核实归属的论文暂不纳入。</p>
    <button className="subtle" onClick={browse}>去选论文</button></div>;
  return <div>
    <div className="pp-flex">
      <button className="primary" onClick={()=>download(runId,records)}><Download size={15}/>导出所选 RIS · {records.length}</button>
      {records.length<MAX_COMPARE&&<button className="subtle" onClick={browse}>继续选文</button>}
      <button className="plain" onClick={()=>change([])}>清空对照</button>
    </div>
    <p className="hint">{temporary?"浏览器无法保存，本次选择仅在当前页面有效。":"已在本浏览器按报告保存选择。"}RIS 仅含原始书目信息。请核对数据集、基线与指标口径后再比较数值。AI 评审不代表同行评议。</p>
    <div className="pp-matrix" tabIndex={0} role="region" aria-label="论文证据对照，可左右滚动">
      <table aria-label="论文证据对照"><thead><tr><th scope="col">对照项</th>
        {records.map(({paper:p})=><th scope="col" key={p.id}>
          <button className="pp-titlelink" onClick={()=>show(p)}>{p.title}</button>
          <small>{[p.authors?.[0],p.published?.slice(0,10)].filter(Boolean).join(" · ")}</small>
          <button className="pp-remove" aria-label={"移除 "+p.id} onClick={()=>change(records.map(r=>r.paper.id).filter(id=>id!==p.id))}>移除</button>
        </th>)}</tr></thead>
        <tbody>{rows.map(([label,value])=><tr key={label}><th scope="row">{label}</th>
          {records.map(r=><td key={r.paper.id}>{value(r)||<span>{r.card.ai?"材料未提供":"未提取，请核对原文"}</span>}</td>)}</tr>)}</tbody>
      </table>
    </div>
  </div>
}
