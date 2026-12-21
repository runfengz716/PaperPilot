import React,{useEffect,useState} from "react";
import {Plus,RadioTower,RefreshCw,FileUp,Settings2,Search,ChevronLeft,ChevronRight,Network,UserRound,Building2,FlaskConical,ArrowUpRight,LoaderCircle,Star,X} from "lucide-react";

const kinds={author:"研究者",institution:"机构",lab:"实验室"};
const filters={"":"全部",recommended:"推荐",rising:"新近活跃",followed:"已关注",candidate:"待核实",seed:"已导入",duplicate:"重名",ignored:"已忽略"};
const split=s=>typeof s==="string"?s.split(/[,，]/).map(t=>t.trim()).filter(Boolean):s||[];
const present=v=>Array.isArray(v)?v.join(", "):v||"";
function Graph({edges,pick}){
  const nodes=new Map();
  for(const e of edges){
    for(const [id,name] of [[e.source_id,e.source],[e.target_id,e.target]]){
      const n=nodes.get(id)||{id,name,total:0};
      n.total+=e.weight;nodes.set(id,n);
    }
  }
  const selected=[...nodes.values()].sort((a,b)=>b.total-a.total).slice(0,12);
  const points=new Map(selected.map((n,i)=>{
    const angle=Math.PI*2*(i-1)/Math.max(1,selected.length-1)-Math.PI/2;
    return [n.id,{...n,x:340+(i?205*Math.cos(angle):0),y:215+(i?168*Math.sin(angle):0)}];
  }));
  const [focus,setFocus]=useState(null);
  return <div className="detail">
    <p className="hint">按论文关联发现研究线索。名称相同不代表同一个人，点击名称可在信号源中检索。</p>
    {!!selected.length&&<><svg viewBox="0 0 680 440" role="group" aria-label="合作关系图" className="pp-graph">
      {edges.map((e,i)=>{
        const a=points.get(e.source_id),b=points.get(e.target_id);
        if(!a||!b)return null;
        const active=focus===a.id||focus===b.id;
        return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={active?"#198461":"#82b19e"} strokeWidth={Math.min(7,1+e.weight)} opacity={!focus||active?0.65:0.12}/>;
      })}
      {[...points.values()].map((n,i)=><g key={n.id} transform={"translate("+n.x+","+n.y+")"} role="button" aria-label={n.name} tabIndex="0" onClick={()=>pick(n.name)} onKeyDown={e=>{if(e.key==="Enter")pick(n.name)}} onMouseEnter={()=>setFocus(n.id)} onMouseLeave={()=>setFocus(null)} onFocus={()=>setFocus(n.id)} onBlur={()=>setFocus(null)}>
        <title>{n.name}</title><circle r={i===0?15:10} fill={focus===n.id?"#e4942c":"#157355"} stroke="white" strokeWidth="3"/>
        <text y={n.y<200?-17:29} textAnchor="middle" fontSize={15} fill="#153d31" stroke="#f5faf6" strokeWidth="4" paintOrder="stroke">{n.name.length>19?n.name.slice(0,18)+"…":n.name}</text>
      </g>)}
    </svg><small>展示关联较多的 12 个以内署名。下方数字为共同署名的论文篇数。</small></>}
    {edges.length?edges.map((e,i)=><div key={i} className="pp-edge">
      <button onClick={()=>pick(e.source)}>{e.source}</button><span><b>{e.weight}</b></span><button onClick={()=>pick(e.target)}>{e.target}</button>
    </div>):<p>还没有关联数据，先扫描本地论文。</p>}
  </div>
}

export default function Signals({api,token,Modal,notify,ask}){
  const [q,search]=useState(""),[status,filter]=useState(""),[kind,select]=useState(""),[page,go]=useState(1),[rev,refresh]=useState(0);
  const [data,load]=useState(null),[monitor,schedule]=useState(null),[busy,start]=useState(false),[loading,wait]=useState(false),[error,warn]=useState("");
  const [panel,dialog]=useState(""),[src,pick]=useState(null),[target,merge]=useState(""),[lookup,term]=useState(""),[type,setType]=useState("author"),[hits,result]=useState(null),[csv,file]=useState(""),[preview,diff]=useState(null);
  useEffect(()=>{
    let live=true;
    wait(true);
    const timer=setTimeout(async()=>{
      try{
        const r=await api("network?"+new URLSearchParams({q,status,kind,page}));
        if(live)load(r);
      }catch(e){if(live)warn(e.message)}finally{if(live)wait(false)}
    },220);
    return ()=>{live=false;clearTimeout(timer)}
  },[q,status,kind,page,rev])
  const stats=data?.stats||{};
  const close=()=>{dialog("");warn("")};
  const open=(name,item)=>{warn("");dialog(name);pick(item);merge("");term("");setType("author");result(null);file("");diff(null)};
  async function action(body,done,path="network"){
    if(busy||!token)return;
    start(true);warn("");
    try{
      const r=await api(path,body,token);
      if(done)done(r);
      else {close();refresh(n=>n+1);notify(r.message||"已更新")}
    }catch(e){warn(e.message)}finally{start(false)}
  }
  const find=name=>{close();search(name);filter("");select("");go(1)};
  const change=x=>pick({...src,...x});
  const save=e=>{
    e.preventDefault();
    const {id,name,org,kind,external_id,topics,aliases}=src;
    action({action:id?"edit":"add",id,name:name.trim(),org,kind,external_id,aliases:split(aliases),topics:split(topics)});
  };
  const origin=x=>ask({mode:"profile",entity:x.name,kind:x.kind,question:"梳理"+(kinds[x.kind]||"")+" "+x.name+" 在 arXiv 上的研究成果与技术路线。"});
  const problem=<>{busy&&<div className="line pp-loading"><LoaderCircle className="spin" size={16}/>正在处理…</div>}{error&&<p className="advice" role="alert">{error}</p>}</>;
  const card=(x,i,external=false)=>{
    const Icon=({author:UserRound,institution:Building2,lab:FlaskConical})[x.kind]||UserRound;
    return <div className="pp-source" key={x.id||i}>
      <span><Icon size={19}/></span>
      <div>
        <button className="pp-name" onClick={()=>open("编辑信号源",external?{...x,id:undefined}:x)}>{x.name}</button>
        <div className="pp-sub">{[kinds[x.kind],x.org,external?x.external_id:"#"+x.id,!external&&filters[x.status]].filter(Boolean).join(" · ")}</div>
        {!!x.topics?.length&&<div className="pp-flex">{split(x.topics).slice(0,5).map((s,j)=><span key={j} className="tag">{s}</span>)}</div>}
        {x.reason&&<small>{x.reason}</small>}
        {!external&&x.papers>0&&<details className="pp-log"><summary>关联 {x.papers} 篇 · 关注优先级 {x.level} · {x.score} 分</summary><p>{Object.entries(x.breakdown||{}).map(([k,v])=>k+" "+v).join(" · ")}</p><p>其中 {x.rated||0} 篇有 AI 复评分，缺少的线索不加分。仅用于安排关注顺序。</p></details>}
      </div>
      <div className="pp-flex">
        {external?<button className="subtle" onClick={()=>open("添加信号源",{...x,id:undefined})}>添加</button>:<>
          <button className="subtle" onClick={()=>origin(x)}>研究画像 <ArrowUpRight size={13}/></button>
          <button className="icon" disabled={busy} title={x.status==="followed"?"取消关注":"关注"} aria-label={x.status==="followed"?"取消关注":"关注"} onClick={()=>action({action:x.status==="followed"?"watch":"follow",id:x.id})}><Star fill={x.status==="followed"?"#e2b14d":"none"}/></button>
          <button className="icon" title="详情与管理" aria-label="详情与管理" onClick={()=>open("编辑信号源",x)}><Settings2/></button>
        </>}
      </div>
    </div>
  };
  return <div className="pp-signals">
    <div className="pp-title">
      <div><h1>信号源中心</h1><p className="hint">发现并追踪研究者、机构与实验室。候选线索需核实后使用。</p></div>
      <div className="pp-flex">
        <button className="subtle" onClick={()=>open("拓展公开来源")}>拓展公开来源</button>
        <button className="subtle" disabled={busy} onClick={()=>action(undefined,r=>{schedule(r);open("持续更新")},"monitor")}><Settings2 size={15}/>持续更新</button>
        <button className="subtle" disabled={busy} onClick={()=>open("导入信号源")}><FileUp size={15}/>导入</button>
        <button className="primary" disabled={busy} onClick={()=>open("发现信号源")}><Plus size={16}/>发现信号源</button>
      </div>
    </div>
    {!panel&&problem}
    <div className="pp-metrics">
      {[["all","全部信号源",""],["candidate","候选线索","candidate"],["followed","已关注","followed"],["papers","已扫描论文"],["coverage","署名匹配率"]].map(([k,t,s])=>
        <button key={k} disabled={s===undefined} onClick={()=>{filter(s);search("");select("");go(1)}}>
          <small>{t}</small><b>{stats[k]??"—"}{k==="coverage"?"%":""}</b>
        </button>)}
    </div>
    <div className="pp-flex pp-actions">
      <button className="plain" disabled={busy||!token} onClick={()=>action({action:"scan"})}><RefreshCw size={14}/>扫描本地论文</button>
      <button className="plain" onClick={()=>open("合作关系")}><Network size={15}/>合作关系</button>
      <small>匹配率仅统计论文署名与种子或关注名称的重合，未经身份核验。</small>
    </div>
    <section className="card">
      <div className="pp-tabs">
        {Object.entries(filters).map(([s,t])=><button key={s} className={s===status?"active":""} onClick={()=>{filter(s);go(1)}}>{t}</button>)}
      </div>
      <div className="pp-flex pp-find">
        <input aria-label="搜索信号源" placeholder="搜索姓名、机构、研究方向…" value={q} onChange={e=>{search(e.target.value);go(1)}}/>
        <select aria-label="类型筛选" value={kind} onChange={e=>{select(e.target.value);go(1)}}><option value="">所有类型</option>{Object.entries(kinds).map(([k,t])=><option key={k} value={k}>{t}</option>)}</select>
        {loading?<LoaderCircle className="spin" size={17}/>:<small>{data?.total||0} 条</small>}
      </div>
      {data?.items?.map((x,i)=>card(x,i))}
      {!loading&&!data?.items?.length&&<div className="empty">
        <RadioTower/>{stats.all?"没有匹配的信号源":"从本地名单或已采集的论文开始"}
        <button className="subtle" onClick={()=>stats.all?find(""):open("导入信号源")}>{stats.all?"清除筛选":"预览本地 CSV"}</button>
      </div>}
      {data?.pages>1&&<footer className="pagination">
        <button className="subtle" disabled={page<=1||loading} onClick={()=>{go(page-1);window.scrollTo(0,0)}}><ChevronLeft size={16}/>上一页</button>
        {page} / {data.pages}
        <button className="subtle" disabled={page>=data.pages||loading} onClick={()=>{go(page+1);window.scrollTo(0,0)}}>下一页<ChevronRight size={16}/></button>
      </footer>}
    </section>
    {panel&&<Modal key={panel} title={panel} onClose={()=>{if(!busy)close()}} wide={!!src||panel==="发现信号源"||panel==="合作关系"}>
      <div className="pp-dialog-msg">{problem}</div>
      {panel==="合作关系"&&<Graph edges={data?.edges||[]} pick={find}/>}
      {panel==="拓展公开来源"&&<div className="detail pp-form">
        <p className="hint">从精选论文和实验室官网导入 arXiv 论文，自动去重并提取候选署名。无需调用模型。</p>
        <div className="pp-flex">{Object.entries({hf:"Hugging Face 今日精选",sail:"斯坦福 SAIL · 会议选集",tsail:"清华 TSAIL · 精选论文",vision:"Stanford Vision Lab"}).map(([feed,label])=>
          <button key={feed} className="subtle" disabled={busy} onClick={()=>action({action:"discover_feed",feed})}>{label}</button>)}</div>
        <label>其他会议、实验室或个人的公开成果列表<textarea style={{width:"100%",marginTop:8,padding:12}} rows={5} value={lookup} onChange={e=>term(e.target.value)} placeholder="粘贴包含 arXiv 编号或链接的文字，最多 300 篇。"/></label>
        <footer><button className="primary" disabled={busy||!lookup.trim()} onClick={()=>action({action:"discover_feed",feed:"list",text:lookup})}>导入论文并发现作者</button></footer>
      </div>}
      {panel==="持续更新"&&monitor&&<form className="pp-form" onSubmit={e=>{e.preventDefault();action({topic:monitor.topic,days:monitor.days,enabled:monitor.enabled},null,"monitor")}}>
        <p className="hint">服务运行时按北京时间同步新论文与旧文修订，不调用模型。推荐填写机器学习、智能体、多模态、强化学习或英文关键词。</p>
        <label className="toggle">启用自动采集<input type="checkbox" checked={monitor.enabled} onChange={e=>schedule({...monitor,enabled:e.target.checked})}/></label>
        <label>研究主题<input maxLength={100} value={monitor.topic} required onChange={e=>schedule({...monitor,topic:e.target.value})}/></label>
        <label>更新频率<select value={monitor.days} onChange={e=>schedule({...monitor,days:Number(e.target.value)})}><option value="1">每日</option><option value="7">每周</option></select></label>
        <p className="hint">最近运行 {monitor.last||"暂无"} · {monitor.note}</p>
        <footer><button type="button" onClick={close}>取消</button><button className="primary" disabled={busy}>保存设置</button></footer>
      </form>}
      {panel==="导入信号源"&&<div className="detail">
        <p className="hint">选择含 name 列的 UTF-8 CSV 文件，或在配置的目录下读取《信号源信息.csv》。原始名单保留在本机。</p>
        <input type="file" accept=".csv" disabled={busy} onChange={async e=>{diff(null);file("");const f=e.target.files?.[0];if(f)file(await f.text())}}/>
        {preview&&<div className="pp-fields">
          {Object.entries({total:"共计",added:"新增",changed:"变化",removed:"源表移除",duplicates:"重名"}).map(([k,t])=><p key={k}>{t} <b>{preview[k]}</b></p>)}
        </div>}
        <footer>
          <button className="subtle" disabled={busy} onClick={()=>action({action:"preview",csv:csv||undefined},r=>diff(r.preview))}>预览差异</button>
          <button className="primary" disabled={!preview||busy} onClick={()=>action({action:"import",csv:csv||undefined,digest:preview.digest})}>确认导入</button>
        </footer>
      </div>}
      {panel==="发现信号源"&&<form className="pp-form" onSubmit={e=>{e.preventDefault();result(null);action(type==="references"?{action:"references",id:lookup.trim()}:{action:"lookup",kind:type,q:lookup.trim()},type==="references"?null:r=>result(r.items))}}>
        <p className="hint">使用公开名称检索学术索引，机构和实验室建议使用英文署名。也可以输入 arXiv 编号，从参考文献与被引论文发现作者。</p>
        <div className="pp-flex">
          <select value={type} aria-label="发现渠道" onChange={e=>{setType(e.target.value);result(null)}}>{Object.entries({...kinds,references:"参考与被引"}).map(([k,t])=><option key={k} value={k}>{t}</option>)}</select>
          <input value={lookup} placeholder={type==="references"?"arXiv 编号":"输入名称"} required maxLength={150} onChange={e=>term(e.target.value)}/>
          <button className="primary" disabled={busy}><Search size={15}/>{type==="references"?"发现候选":"查询"}</button>
        </div>
        <button type="button" className="plain pp-manual" onClick={()=>open("添加信号源",{name:lookup,kind:type==="references"?"author":type})}>手动添加信号源</button>
        <div onClick={e=>{if(e.target.closest("button"))e.preventDefault()}}>{hits?.map((x,i)=>card(x,i,true))}</div>
        {hits&&!hits.length&&<p>未找到结果</p>}
      </form>}
      {src&&<form className="pp-form" onSubmit={save}>
        <div className="pp-fields">
          <label>名称 {src.id?"#"+src.id:""}<input required value={src.name} onChange={e=>change({name:e.target.value})}/></label>
          <label>类型<select value={src.kind} onChange={e=>change({kind:e.target.value})}>{Object.entries(kinds).map(([k,t])=><option key={k} value={k}>{t}</option>)}</select></label>
          {[["org","机构署名"],["external_id","外部标识"],["aliases","别名"],["topics","研究方向"]].map(([k,t])=><label key={k}>{t}
            <input value={present(src[k])} placeholder={["aliases","topics"].includes(k)?"多个值用逗号分隔":""} onChange={e=>change({[k]:e.target.value})}/>
          </label>)}
        </div>
        {src.links?.filter(x=>/^https?:\/\//.test(x.url)).map((x,i)=><a className="pp-linkout" key={i} href={x.url} target="_blank" rel="noreferrer">{x.title||x.url} ↗</a>)}
        {src.id&&<details className="pp-log"><summary>合并重复对象</summary>
          <p className="hint">请先核实身份。将当前记录合并到目标编号，可在主记录中撤销最近一次合并。</p>
          <div className="pp-flex">
            <input aria-label="目标编号" inputMode="numeric" value={target} onChange={e=>merge(e.target.value)} placeholder="输入目标编号"/>
            <button type="button" className="subtle" disabled={!/^\d+$/.test(target)||busy} onClick={()=>{if(confirm("确认合并到 #"+target+"？"))action({action:"merge",id:src.id,target:Number(target)})}}>确认合并</button>
            <button type="button" className="subtle" disabled={busy} onClick={()=>action({action:"undo",id:src.id})}>撤销合并</button>
          </div>
        </details>}
        <footer className="multi">
          {src.id&&[["watch","观察"],["ignore","忽略"],["follow","关注"]].map(([k,t])=><button type="button" key={k} className="subtle" disabled={busy} onClick={()=>action({action:k,id:src.id})}>{t}</button>)}
          <button className="primary" disabled={busy||!src.name?.trim()}>{src.id?"保存修改":"确认添加"}</button>
        </footer>
      </form>}
    </Modal>}
  </div>
}
