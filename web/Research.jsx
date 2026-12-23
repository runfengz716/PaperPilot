import React, {useEffect, useState, useRef} from "react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import Compare, {useComparison} from "./Compare.jsx";
import {catalogue, MAX_COMPARE} from "./literature.mjs";
import {ArrowUp, ArrowUpRight, ArrowLeft, ArrowRight, History, UserRoundSearch, ChartNoAxesCombined, Newspaper, SlidersHorizontal, ChevronRight, Plus, Copy, Bookmark, LoaderCircle, Download, ScanSearch, RadioTower, Network, BookOpen, CirclePause, RefreshCw, Files, X} from "lucide-react";

const modes = {auto:"自动调度",trend:"趋势分析",profile:"研究画像",digest:"论文日报",paper:"论文精读"};
const sources = {auto:"自动检索",library:"本地论文库",saved:"我的收藏",followed:"已关注信号源",previous:"上轮论文"};
const statuses = {running:"研究中",completed:"已完成",failed:"未完成",cancelled:"已取消",clarify:"待确认"};
const kinds = {author:"研究者",institution:"机构",lab:"实验室"};
const defaults = {mode:"auto",source:"auto",depth:"abstract",budget:12,limit:500,entity:"",kind:"",days:""};
const suggested = [
  [ChartNoAxesCombined, "trend", "最近 7 天机器学习有哪些值得关注的新方向？与前一周对比。"],
  [UserRoundSearch, "profile", "梳理 Google DeepMind 近 90 天的 Agent 研究路线和代表论文。"],
  [Newspaper, "digest", "从本地论文库选出 10 篇值得精读的 AI 论文，生成中文日报。"]
];
function Select({label,options,value,onChange}) {
  return <select aria-label={label} value={value} onChange={e=>onChange(e.target.value)}>
    {Object.entries(options).map(([key,name])=><option key={key} value={key}>{name}</option>)}
  </select>
}

function Options({config,save,close,Modal}) {
  const [v,set] = useState(config);
  const patch=x=>set(s=>({...s,...x}));
  return <Modal title="研究设置" onClose={close}>
    <form className="pp-form" onSubmit={e=>{e.preventDefault();save(v)}}>
      <div className="pp-fields">
        <label>研究对象<input value={v.entity} onChange={e=>patch({entity:e.target.value})} maxLength={200} placeholder="从问题识别"/></label>
        <label>对象类型<Select label="对象类型" value={v.kind} options={{"":"自动识别",...kinds}} onChange={kind=>patch({kind})}/></label>
        {[
          ["days","最近天数",0,36500,"自动 · 0 为不限"],
          ["limit","每个时段检索上限",0,100000],
          ["budget","AI 分析上限（篇）",1,100],
        ].map(([k,t,min,max,tip])=><label key={k}>{t}
          <input type="number" min={min} max={max} value={v[k]} required={!tip} placeholder={tip} onChange={e=>patch({[k]:e.target.value===""?"":Number(e.target.value)})}/>
        </label>)}
        <label>阅读深度<Select label="阅读深度" value={v.depth} options={{abstract:"读摘要", full:"优先读全文"}} onChange={depth=>patch({depth})}/></label>
      </div>
      <p className="hint">检索上限设为 0 可请求全量，可能耗时较长。正文模式最多 12 篇，篇幅较长时阅读节选，下载失败时回退到摘要。</p>
      <label className="toggle">启用 DeepSeek 分析<input type="checkbox" checked={v.ai} onChange={e=>patch({ai:e.target.checked})}/></label>
      <p className="hint">启用后会向模型发送问题与论文材料，按实际用量计费。关闭后使用本地规则分析，在线检索仍可能联网。</p>
      <footer><button type="button" className="plain" onClick={()=>set({...defaults,ai:v.ai})}>恢复默认</button><button className="primary">应用设置</button></footer>
    </form>
  </Modal>
}

function Answer({run,notify,Modal,token,saved,toggle,api,ask,signals}) {
  const {markdown="",ranking=[],cards=[],topics=[]}=run.result||{};
  const papers=run.papers||[];
  const entries=React.useMemo(()=>catalogue(papers,cards),[papers,cards]);
  const selection=useComparison(run.id,entries);
  const [checked,check]=useState([]),[reviewNote,review]=useState("");
  async function confirmBatch(){
    const evidence=prompt("确认已核对选中论文的署名？请填写依据或官方主页链接。这些论文将用于 "+run.plan.entity+" 的画像。");
    if(!evidence?.trim())return;
    try{
      review((await api("network",{action:"review_batch",id:run.id,papers:checked,evidence},token)).message);
      check([]);
    }catch(e){review(e.message)}
  }
  const [tab,go]=useState("report"),[paper,setPaper]=useState(null),[q,search]=useState(""),[scope,filter]=useState(""),[n,more]=useState(20),[refs,report]=useState("");
  const show=(p)=>{setPaper(p);report("")};
  const byId=React.useMemo(()=>{
    const index=new Map(papers.map(p=>[p.id,p]));
    for(const [id,entry] of entries)index.set(id,entry.paper);
    return index;
  },[papers,entries]);
  const ranks=React.useMemo(()=>new Map(ranking.map(p=>[p.id,p.rank])),[ranking]);
  const orderedCards=React.useMemo(()=>[...cards].sort((a,b)=>(ranks.get(a.id)??Infinity)-(ranks.get(b.id)??Infinity)),[cards,ranks]);
  const find=(id)=>byId.get(id)||cards.find(p=>p.id===id)||ranking.find(p=>p.id===id);
  const selected=paper&&entries.get(paper.id);
  const card=selected&&selected.paper===paper?selected.card:null;
  const detail=card&&ranking.find(p=>p.id===paper.id);
  const display=tab==="ranks"?ranking:tab==="cards"?orderedCards:papers;
  const query=q.trim().toLowerCase();
  const list=React.useMemo(()=>{
    if(tab==="report"||tab==="compare")return [];
    if(!query&&!scope)return display;
    return display.filter(p=>{
      const source=tab==="papers"?p:byId.get(p.id);
      return (!scope||p.window===scope)&&[p.id,source?.version,p.title,source?.authors,p.headline].join(" ").toLowerCase().includes(query);
    });
  },[tab,display,query,scope,byId]);
  async function references(){
    report("正在查找参考文献与被引论文…");
    try {const r=await api("network",{action:"references",id:paper.id},token);report(r.message||"已更新信号源")}
    catch(e){report(e.message)}
  }
  async function verify(decision){
    const evidence=decision==="confirm"?prompt("请核对原文署名，填写证据或官方成果页链接。记录只用于当前对象。"):"";
    if(decision==="confirm"&&!evidence?.trim())return;
    try{report((await api("network",{action:"verify",id:run.id,paper:paper.id,decision,evidence},token)).message)}
    catch(e){report(e.message)}
  }
  return <>
    <div className="pp-tabs">
      {[["report","研究报告"],["cards","解读",cards.length],["compare","对照",selection.records.length],["ranks","评分",ranking.length],["papers","论文",papers.length]].map(([k,t,count])=>
        <button key={k} className={tab===k?"active":""} onClick={()=>{go(k);search("");filter("");more(20)}}>{t} {count}</button>)}
    </div>
    {tab==="compare" ? <Compare selection={selection} show={show} browse={()=>{search("");filter("");more(20);go("cards")}}/> : tab==="report" ? <>
      {run.plan?.mode==="digest"&&ranking.length>0&&!markdown.includes("论文编号对应评分总排名")&&
        <p className="hint">历史日报按栏目编号。追问「第几篇」时请以评分总排名为准，或点论文链接继续精读。</p>}
      <div className="pp-prose">
        <Markdown skipHtml remarkPlugins={[gfm]} components={{a:({href,children})=>{
          if (!/^https?:\/\//i.test(href||"")) return <span>{children}</span>;
          const target=href.match(/^https?:\/\/arxiv\.org\/abs\/(.+)$/i);
          const p=target&&find(target[1].replace(/v\d+$/,""));
          return p?<button className="pp-citation" onClick={()=>show(p)}>{children}</button>:<a target="_blank" href={href} rel="noreferrer">{children}</a>
        },img:({alt})=><span>{alt}</span>}}>{markdown||"本次任务没有生成报告，请检查检索范围和运行记录。"}</Markdown>
      </div>
      {!!topics.length&&<div className="pp-topic">
        <h4>继续探索</h4>
        {topics.slice(0,8).map((t,i)=><button key={i} onClick={()=>ask("展开第"+(i+1)+"个方向（"+t.name+"），比较代表性论文的方法与局限。")}>{t.name} · {t.count} <ArrowUpRight size={13}/></button>)}
      </div>}
    </> : <div className="pp-rows">
      <div className="pp-flex">
        <input placeholder="筛选标题、作者或编号" value={q} aria-label="搜索结果" onChange={e=>{search(e.target.value);more(20)}}/>
        {tab==="papers"&&<Select label="核验范围" options={{"":"全部论文",current:"本期",baseline:"对照期",pending:"待核实"}} value={scope} onChange={s=>{filter(s);more(20)}}/>}
      </div>
      {!!entries.size&&<div className="pp-flex"><button className="subtle" onClick={()=>go("compare")}>查看对照 · {selection.records.length}/{MAX_COMPARE}</button>
        <small>{selection.temporary?"当前选择无法持久保存":selection.records.length>=MAX_COMPARE?"已选满，可取消后更换":"勾选对照，比较方法与原文，导出 RIS"}</small></div>}
      {tab==="ranks"&&<p className="hint">总分 100，点击查看各维度与理由。AI 复评与本地初筛分组排序，两组分数不直接比较。</p>}
      {tab==="papers"&&!!run.stats.pending&&<div className="pp-flex"><button disabled={!checked.length} onClick={confirmBatch} className="subtle">核实所选归属 · {checked.length}</button><small>{reviewNote||"请先逐篇核对原文署名"}</small></div>}
      {list.slice(0,n).map((p,i)=><div key={p.id+i} style={{display:"flex",alignItems:"center",gap:8}}>
        {p.window==="pending"&&<input type="checkbox" aria-label={"核对 "+p.id} style={{width:17,height:17,flexShrink:0}} checked={checked.includes(p.id)} onChange={e=>check(e.target.checked?[...checked,p.id]:checked.filter(id=>id!==p.id))}/>}
        <button className="pp-paper" style={{minWidth:0}} onClick={()=>show(tab==="papers"?p:find(p.id)||p)}>
        {tab==="ranks"&&<strong>{p.score}<small> /100</small></strong>}
        <div>
          <b>{p.headline||p.title}</b>
          <div className="pp-sub">
            {tab==="ranks"?(p.ai?"AI 复评":"本地初筛")+" · 第 "+p.rank+" 名"+(p.selected?" · 已入选":""):
             [ranks.has(p.id)?"第 "+ranks.get(p.id)+" 名":null,p.window==="pending"?"待核实":p.window==="baseline"?"对照期":"本期",
              tab==="cards"?(p.ai?"AI 复评":"本地提取"):null,(p.published||byId.get(p.id)?.published)?.slice(0,10),(p.authors||byId.get(p.id)?.authors)?.slice(0,3).join("、"),p.section].filter(Boolean).join(" · ")}
          </div>
          {(p.summary||p.reason)&&<p>{p.summary||p.reason}</p>}
        </div>
        <ChevronRight size={17}/>
      </button>{(tab!=="papers"||entries.get(p.id)?.paper===p)&&selection.pick(p.id)}</div>)}
      {!list.length && <div className="empty">暂无符合条件的结果</div>}
      {list.length>n&&<button className="plain" onClick={()=>more(n+30)}>再看 {Math.min(list.length-n,30)} 篇</button>}
    </div>}
    <div className="pp-exports">
      <button className="subtle" disabled={!markdown} onClick={async()=>{try{await navigator.clipboard.writeText(markdown);notify("已复制 Markdown 报告")}catch{notify("无法访问剪贴板，可下载 Markdown")}}}><Copy size={14}/>复制</button>
      {["md","csv","json"].map(k=><a className="subtle" key={k} download href={"/api/research/"+run.id+"/"+k}><Download size={14}/>{k==="md"?"Markdown":k.toUpperCase()}</a>)}
    </div>
    {paper&&<Modal title="论文证据" onClose={()=>show(null)} wide>
      <div className="detail pp-evidence">
        <h3>{paper.title}</h3>
        <p className="hint">{paper.authors?.join(", ")} · {paper.published?.slice(0,10)} · {paper.version||paper.id}{detail&&" · 第 "+detail.rank+" 名"}</p>
        {paper.evidence&&<p className="advice">{paper.evidence}</p>}
        {paper.repo&&<a href={paper.repo} target="_blank" rel="noreferrer">查看开源仓库 ↗</a>}
        {paper.collection_page?.startsWith("https://")&&<a href={paper.collection_page} target="_blank" rel="noreferrer">查看实验室成果页 ↗</a>}
        {!!run.plan.entity&&<div className="pp-flex"><b>{run.plan.entity}</b>
          <button className="subtle" onClick={()=>verify("confirm")}>确认归属</button>
          <button className="subtle" onClick={()=>verify("exclude")}>排除此文</button>
          <button className="plain" onClick={()=>verify("clear")}>撤销核验</button></div>}
        {detail&&<>
          <h4>{detail.ai?"AI 复评":"本地初筛"} · {detail.score} / 100</h4>
          <div className="pp-flex">{Object.entries(detail.scores||{}).map(([k,v])=><span className="tag" key={k}>{k} {v}/5</span>)}</div>
          <p className="hint">{detail.reason}</p>
        </>}
        {card&&<>
          <span className="number">{card.ai?"AI 解读":"本地提取"} · {({full:"全文",abstract:"摘要",excerpt:"正文节选"})[card.depth]}</span>
          {[["summary","概览"],["method","方法"],["result","结果"],["limitation","局限"],["quote","原文证据 · "+(card.location||"")]].map(([k,v])=>card[k]&&<React.Fragment key={k}><h4>{v}</h4><p>{card[k]}</p></React.Fragment>)}
        </>}
        {paper.abstract&&<><h4>原始摘要</h4><p className="abstract">{paper.abstract}</p></>}
        {refs&&<p className="hint">{refs} <button onClick={signals}>查看信号源 →</button></p>}
        <footer className="multi">
          {entries.get(paper.id)?.paper===paper&&selection.pick(paper.id)}
          <button className="subtle" onClick={()=>toggle(paper)}><Bookmark size={15} fill={saved.includes(paper.id)?"currentColor":"none"}/>{saved.includes(paper.id)?"已收藏":"收藏"}</button>
          <button className="subtle" onClick={references} disabled={refs.startsWith("正在")}><Network size={15}/>发现引用作者</button>
          <button className="subtle" onClick={()=>{show(null);ask("精读 arXiv "+paper.id+" 的方法、实验和局限。","paper")}}>继续精读</button>
          <a className="primary" href={card?.url||"https://arxiv.org/abs/"+(paper.version||paper.id)} target="_blank" rel="noreferrer">原文 <ArrowUpRight size={15}/></a>
        </footer>
      </div>
    </Modal>}
  </>
}


const duration = ms => ms < 1000 ? ms+" 毫秒" : (ms / 1000).toFixed(1)+" 秒";
function RunReview({run}) {
  const stats=run.stats||{}, calls=stats.modelCalls||[], quality=stats.quality||{};
  if(!stats.stages?.length || run.status==="running")return null;
  const local=run.status==="completed" && stats.current>0 && !quality.current?.verified;
  const noMatch=run.status==="completed" && stats.current===0 && !stats.pending;
  const gap=run.mode==="trend" && run.plan?.baseline_start && !quality.baseline?.verified;
  return <section className="pp-review" aria-label="任务复盘">
    {noMatch?<p>未找到当期论文。请放宽时间或来源范围，再重新检索。</p>:
      local?<p>{run.ai?"本次没有通过评审的当期解读":"本次使用本地规则"}，结果仅供初筛。请查看摘要后再做判断。</p>:
      gap&&run.status==="completed"?<p>缺少通过评审的对照期论文，暂不能推断发展趋势。</p>:null}
    {Object.entries(quality).map(([k,c])=><div key={k} className="pp-audit-line">
      <b>{k==="current"?"当期":"对照期"}</b>
      <span>可读 {c.total}</span><span>计划选读 {c.planned}</span><span>通过评审 {c.verified}</span>
      <span>读取正文 {c.pdfRead}</span><span>引用正文 {c.pdfCited}</span>
      {run.mode==="digest"&&k==="current"&&<span>{local?"初筛":"入选"} {stats.selected}</span>}
    </div>)}
    <details>
      <summary>任务耗时 {duration(stats.durationMs)} · 模型调用 {calls.length} 次 · 查看明细</summary>
      <div className="pp-audit-line">{stats.stages.map(s=><span key={s.name}>{s.name} {duration(s.ms)}</span>)}</div>
      {calls.map((c,i)=><div className="pp-audit-line" key={i}>
        <b>{c.role}</b><span>{c.status}</span><span>{duration(c.ms)}</span><span>{c.tokens} tokens</span>
      </div>)}
      <small>调用耗时已包含在各阶段内。次数按应用请求计，模型返回后仍需校验。用量以接口回传为准。</small>
    </details>
  </section>
}

export default function Research(props){
  const {visible,api,token,Modal,notify,Landscape,stamp,draft,clearDraft,signals}=props;
  const [index,setIndex]=useState({runs:[]}),[id,select]=useState(""),[run,setRun]=useState(null),[question,type]=useState(""),[v,set]=useState(defaults),[modal,dialog]=useState(""),[busy,working]=useState(false),[error,warn]=useState(""),[offline,disconnect]=useState(""),[filter,search]=useState(""),[rev,reload]=useState(0);
  const input=useRef(),first=useRef(true);
  useEffect(()=>{
    const restore=()=>{
      const match=location.hash.match(/^#research\/(\d{8}-\d{6}-[a-f0-9]{6})$/);
      if(match)select(match[1]);
    };
    restore();window.addEventListener("hashchange",restore);
    return ()=>window.removeEventListener("hashchange",restore);
  },[]);
  useEffect(()=>{
    if(visible&&id)window.history.replaceState(null,"","#research/"+id);
    else if(!visible&&location.hash.startsWith("#research/"))window.history.replaceState(null,"",location.pathname);
  },[visible,id]);
  const current=id&&run?.id===id?run:null;
  const config={...v,ai:v.ai??(index.configured===true&&(!id||current?.ai===true))};
  const patch=x=>set(s=>({...s,...x}));
  const trigger=(text,opts={})=>{type(text);patch(opts);requestAnimationFrame(()=>input.current?.focus())};
  const open=next=>{select(next);if(!next)window.history.replaceState(null,"",location.pathname);type("");dialog("");set(s=>({...defaults,ai:s.ai}));warn("");window.scrollTo(0,0)};
  useEffect(()=>{
    if(!visible||!draft)return;
    const {question,...options}=draft;
    open("");trigger(question,options);clearDraft();
  },[draft,visible]);
  useEffect(()=>{
    if(!visible)return;
    let alive=true,timeout;
    async function poll(){
      let repeat=7000;
      try{
        const state=await api("research");
        if(!alive)return;
        setIndex(state);disconnect("");
        if(id&&!state.runs.some(x=>x.id===id)){open("");warn("这份研究记录已不存在。");return;}
        if(first.current&&state.active&&!draft&&!question&&!id)select(state.active);
        first.current=false;
        if(state.active)repeat=1400;
        if(id&&(!current||current.status==="running"||state.active===id||current.status!==state.runs.find(r=>r.id===id)?.status)){
          const data=await api("research/"+id);
          if(alive)setRun(data);
          if(data.status==="running")repeat=1400;
        }
      }catch(e){if(alive)disconnect("研究服务暂时不可用，正在重连。"+e.message)}
      if(alive)timeout=setTimeout(poll,repeat);
    }
    poll();
    return ()=>{alive=false;clearTimeout(timeout)}
  },[id,visible,rev,current?.status]);
  async function send(body,action=""){
    if(busy||!token)return;
    working(true);warn("");
    try{
      const result=await api("research"+action,body,token);
      if(action==="/cancel"){notify("已请求停止任务")}
      else {
        setRun(null);select(result.id);type("");set(s=>({...defaults,ai:s.ai,depth:s.depth,budget:s.budget,limit:s.limit}));
        window.scrollTo(0,0)
      }
      reload(n=>n+1)
    }catch(e){warn(e.message)}
    finally{working(false)}
  }
  function submit(e){
    e.preventDefault();
    if(!question.trim()||index.active||!token||busy||current?.status==="running")return;
    const opts=Object.fromEntries(Object.entries(config).filter(([_,x])=>x!==""));
    send({...opts,question:question.trim(),parent:id||undefined});
  }
  const prev=index.runs.find(r=>r.id===current?.parent);
  const running=current?.status==="running";
  const plan=current?.plan||{};
  const stats=current?.stats||{};
  const choices=current?.choices||[];
  const progress=current?.progress||[];
  const records=index.runs.filter(r=>r.question.toLowerCase().includes(filter.toLowerCase()));
  const recent=<div className="pp-history">
    {modal==="history"&&<input autoFocus placeholder="检索过往研究问题" value={filter} onChange={e=>search(e.target.value)}/>}
    {(modal==="history"?records:index.runs.slice(0,9)).map(r=>
      <button key={r.id} className={id===r.id?"active":""} onClick={()=>open(r.id)}>
        <span>{r.question}</span><small>{r.status==="running"&&<LoaderCircle className="spin" size={13}/>} {stamp(r.started)} · {statuses[r.status]||r.status}</small>
      </button>)}
    {!index.runs.length?<p>发起研究后，可在这里回看报告或继续追问。</p>:!records.length&&modal==="history"?<p>没有找到相关记录</p>:null}
  </div>;
  const composer=<form onSubmit={submit} className={"pp-chat "+(id?"follow":"")}>
    <textarea ref={input} aria-label="研究问题" value={question} rows={id?2:3} placeholder={id?"按评分总排名追问「第二篇」，或直接输入 arXiv 编号…":"输入研究主题、研究者姓名、实验室或 arXiv 编号…"} maxLength={2000}
      onChange={e=>type(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();submit(e)}}}/>
    <div className="pp-toolbar">
      <Select label="研究类型" value={config.mode} options={modes} onChange={mode=>patch({mode})}/>
      <Select label="检索来源" value={config.source} options={id?sources:Object.fromEntries(Object.entries(sources).filter(([k])=>k!=="previous"))} onChange={source=>patch({source})}/>
      <button type="button" className="pp-settings" onClick={()=>dialog("config")} title="研究设置" aria-label="研究设置">
        <SlidersHorizontal size={15}/><span>{config.ai?(config.depth==="full"?"优先全文":"摘要")+" · "+config.budget+" 篇":"本地规则"}</span>
      </button>
      <button className="primary" disabled={!question.trim()||busy||!token||!!index.active||running} title="发送问题 (Enter)" aria-label="发送问题">{busy?<LoaderCircle className="spin" size={18}/>:<ArrowUp size={19}/>}</button>
    </div>
    {(config.entity||config.kind||config.days!==""||config.limit!==defaults.limit)&&<button type="button" className="pp-scope" onClick={()=>dialog("config")}>{[config.entity,kinds[config.kind],config.days!==""?(config.days===0?"所有年份":"近 "+config.days+" 天"):"","每期"+(config.limit?("最多 "+config.limit+" 篇"):"不限篇数")].filter(Boolean).join(" · ")}</button>}
  </form>;
  return <div className="pp-layout">
    <div className="pp-side">
      <button className="primary" onClick={()=>{open("");requestAnimationFrame(()=>input.current?.focus())}}><Plus size={17}/>新建研究</button>
      <button className="pp-heading" onClick={()=>{search("");dialog("history")}}><History size={16}/>研究历史<ChevronRight size={15}/></button>
      {modal!=="history"&&recent}
      <button className="pp-heading pp-link" onClick={signals}><RadioTower size={16}/>探索信号源<ArrowUpRight size={15}/></button>
    </div>
    <div className="pp-workspace">
      {offline&&<p className="advice">{offline}</p>}
      {index.active&&index.active!==id&&<button className="pp-running" onClick={()=>open(index.active)}><LoaderCircle className="spin" size={15}/>任务运行中，点击查看进度 <ArrowRight size={15}/></button>}
      {!id?<div>
        <section className="pp-lead">
          <Landscape/>
          <div className="kicker"><span/>RESEARCH ASSISTANT</div>
          <h1>今天想研究什么？</h1>
          <p>追踪前沿进展，循着论文找到背后的研究者。</p>
        </section>
        {composer}
        <p className="pp-note">{config.ai?"DeepSeek 将处理你的问题与论文材料，按实际用量计费。":"本地规则模式，检索公开论文仍需联网。"}{config.mode==="profile"?"机构与实验室建议输入英文署名。":" Shift + Enter 换行"}</p>
        <h2 className="pp-start">快速开始</h2>
        <div className="pp-examples">
          {suggested.map(([Icon,k,t])=><button key={k} onClick={()=>trigger(t,{...defaults,ai:config.ai,mode:k,source:k==="digest"?"library":"auto",...(k==="profile"?{entity:"Google DeepMind",kind:"institution"}:{})})}>
            <b><Icon size={18}/>{modes[k]}<ArrowUpRight size={15}/></b><span>{t}</span>
          </button>)}
        </div>
      </div>:!current?<div className="empty">正在读取研究任务…</div>:<>
        {prev&&<button className="pp-parent" onClick={()=>open(prev.id)}><ArrowLeft size={15}/>上轮研究 · {prev.question}</button>}
        <div className="pp-question">{current.question}</div>
        <section className="card pp-response">
          <div className="pp-flex">
            <img width={26} src="/pilot.svg" alt=""/><b>PaperPilot</b><span className="number">{statuses[current.status]||current.status}</span>
            <small>{stamp(current.started,true)}</small>
            <button className="plain" onClick={async()=>{try{await navigator.clipboard.writeText(location.href);notify("已复制，仅限本机访问")}catch{notify("可直接复制浏览器地址")}}}>复制本机链接</button>
            {running?<button className="subtle" disabled={busy} onClick={()=>send({id},"/cancel")}><CirclePause size={14}/>停止</button>:
              current.status!=="clarify"&&<button className="subtle" disabled={busy||!!index.active} onClick={()=>send({id,ai:config.ai&&current.ai===true},"/retry")}><RefreshCw size={14}/>{config.ai&&current.ai===true?"重试（含 AI）":"本地分析重试"}</button>}
          </div>
          <p className="pp-sub">{[modes[plan.mode],plan.entity,plan.topic,sources[plan.source],plan.days===0?"所有年份":plan.days?"最近 "+plan.days+" 天":"",plan.depth==="full"?"优先全文":""].filter(Boolean).join(" · ")}</p>
          {current.metrics?.length>0&&<p className="pp-sub">扫描 / 命中　{current.metrics.slice(0,4).map(x=>x.source+" "+x.scanned+"/"+x.total).join(" · ")}</p>}
          <div className="pp-flex pp-count">{[["current","本期"],["baseline","对照期"],["pending","待核实"],["analyzed","两期合计通过评审"],["tokens","Tokens"]].map(([k,t])=>stats[k]!=null&&<span key={k}>{t} <b>{stats[k]}</b></span>)}</div>
          <RunReview run={current}/>
          {!!progress.length&&<details className="pp-log">
            <summary>{running?<><LoaderCircle className="spin" size={15}/> {progress.at(-1)}</>:"查看执行过程 · "+progress.length+" 条记录"}</summary>
            {progress.map((m,i)=><p key={i}>{m}</p>)}
            {current.discovery?.message&&<p>{current.discovery.message}</p>}
          </details>}
          {current.error&&<p className="advice">{current.error}</p>}
          {!!current.warnings?.length&&<details className="pp-log" open={current.status==="failed"}><summary>检索范围与核验说明 · {current.warnings.length} 项</summary>{current.warnings.map((w,i)=><p key={i}>{w}</p>)}</details>}
          {current.status==="clarify"&&<div className="pp-clarify">
            <h4>请选择研究对象</h4>
            {choices.map(x=><button key={x.id} disabled={busy} onClick={()=>send({parent:id,question:"选择 "+x.name,choice:x.id,ai:config.ai&&current.ai===true})}><b>{x.name} · {kinds[x.kind]}</b><p>{x.description}</p></button>)}
          </div>}
          {!running&&(current.result?.markdown||current.papers?.length>0)&&<Answer {...props} key={id} run={current} ask={(t,m="auto")=>trigger(t,{source:"previous",mode:m,...(m==="paper"?{depth:"full",budget:1}:{})})}/>}
        </section>
        {!running&&composer}
        {!running&&<p className="pp-note">{config.ai?"追问会发送问题、上轮报告摘录和论文材料，可能产生模型费用。":"已关闭模型调用。自动检索仍会联网。"}</p>}
      </>}
      {error&&<p role="alert" className="advice">{error}</p>}
    </div>
    {modal==="history"&&<Modal title="研究历史" onClose={()=>dialog("")}>{recent}</Modal>}
    {modal==="config"&&<Options config={config} Modal={Modal} close={()=>dialog("")} save={x=>{set(x);dialog("")}}/>}
  </div>
}
