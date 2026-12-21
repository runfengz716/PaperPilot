import React, { useEffect, useRef, useState } from "react";
import {
  ArrowRight, ArrowUpRight, Bookmark, ChevronRight, CircleAlert, Copy,
  FileSearch, LoaderCircle, MessagesSquare, RefreshCw, Search, Sparkles, X,
} from "lucide-react";
import "./knowledge.css";

const examples = [
  ["Agent 评测", "如何评测智能体的任务表现？"],
  ["智能体记忆", "智能体如何学习和利用记忆？"],
  ["模型训练", "强化学习如何改善模型推理能力？"],
];
const kinds = { all: "全部来源", abstract: "论文摘要", pdf: "PDF 正文" };
const defaults = { ai: false, days: 0, saved: false, kind: "all" };
const sourceName = hit => hit.source === "pdf" ? "PDF 正文" + (hit.page ? " · 第 " + hit.page + " 页" : "")
  : hit.source === "title" ? "论文标题" : "论文摘要";
export function paperVersion(paper) {
  const version = [paper.url?.split("/").pop(), paper.version].find(v =>
    typeof v === "string" && v.startsWith(paper.id) && /^v\d{1,4}$/.test(v.slice(paper.id.length)));
  return version || paper.id;
}
const sourceUrl = hit => "https://arxiv.org/" + (hit.source === "pdf" ? "pdf/" : "abs/") +
  paperVersion(hit) + (hit.source === "pdf" && hit.page ? "#page=" + hit.page : "");
const range = d => d ? "近 " + d + " 天" : "全部时间";

function Evidence({ hit, index, saved, open, toggle }) {
  const text = hit.snippet || hit.title;
  const terms = [...new Set((hit.matched || []).filter(t => t && t.length > 1))].slice(0, 24);
  const pattern = terms.map(t => /^[a-z0-9]+$/i.test(t) ? "\\b" + t + "s?\\b"
    : t.replace(/[.*+?^$()|[\]\\{}]/g, "\\$&")).join("|");
  const parts = pattern ? text.split(new RegExp("(" + pattern + ")", "ig")) : [text];
  return <article id={"kb-evidence-" + index} tabIndex={-1} className="kb-hit kb-box">
    <div className="kb-row">
      <b className="kb-num">[{index}]</b>
      <span className="kb-source">{sourceName(hit)}</span>
      <small>{hit.published?.slice(0, 10)}</small>
      <button className={"icon kb-right " + (saved ? "marked" : "")}
        aria-label={saved ? "取消收藏" : "收藏论文"} aria-pressed={saved} onClick={() => toggle(hit.paper)}>
        <Bookmark size={17} fill={saved ? "currentColor" : "none"} />
      </button>
    </div>
    <h3><button onClick={() => open(hit.paper)}>{hit.title}</button></h3>
    {hit.quote && <blockquote><b>回答引用</b>{hit.quote}</blockquote>}
    <p lang="en">{parts.map((part, i) => i % 2 ? <mark key={i}>{part}</mark> : part)}</p>
    <div className="kb-row">
      <small>arXiv · {paperVersion(hit)}</small>
      <button className="kb-link kb-right" onClick={() => open(hit.paper)}>论文详情</button>
      <a className="kb-link" href={sourceUrl(hit)} target="_blank" rel="noreferrer">
        {hit.source === "pdf" ? "打开 PDF" : "打开原文"} <ArrowUpRight size={15}/>
      </a>
    </div>
  </article>;
}

function Answer({ result, follow, notify }) {
  const { question, answer, method, hits, filters, previous } = result;
  async function copy() {
    const refs = hits.flatMap((hit, i) => answer && !hit.quote ? [] :
      ["[" + (i + 1) + "] " + hit.title + " · " + sourceName(hit) + "\n" + (hit.quote || hit.snippet) + "\n" + sourceUrl(hit)]);
    try {
      await navigator.clipboard.writeText([previous, question, answer, "来源", ...refs].filter(Boolean).join("\n\n"));
      notify("已复制回答和论文来源");
    } catch {
      notify("复制失败，请检查浏览器的剪贴板权限");
    }
  }
  function locate(i) {
    const node = document.getElementById("kb-evidence-" + i);
    node?.focus({ preventScroll: true });
    node?.scrollIntoView({ block: "center" });
  }
  return <section className="kb-answer kb-box">
    <div className="kb-row kb-method">
      {method?.includes("DeepSeek") ? <Sparkles size={16}/> : <FileSearch size={16}/>}
      {method} · {range(filters.days)} · {kinds[filters.kind]}{filters.saved && " · 仅收藏"}
    </div>
    {previous && <small>上轮问题 · {previous}</small>}
    <h2>{question}</h2>
    {!answer ? <div className="kb-list">
      <small>命中 {hits.length} 篇论文，点击标题定位原文片段。</small>
      {hits.map((hit, i) => <button key={hit.id} onClick={() => locate(i + 1)}>
        <b className="kb-num">[{i + 1}]</b><span>{hit.title}</span>
      </button>)}
    </div> : <div className="kb-response">
      {(answer || "").split(/(\[\d+\])/g).map((part, i) => {
        const id = Number(part.slice(1, -1));
        return i % 2 && hits[id - 1] ?
          <button key={i} title={hits[id - 1].title} aria-label={"查看证据 " + id}
            className="kb-cite" onClick={() => locate(id)}>{part}</button> : part;
      })}
    </div>}
    {result.tokens > 0 && <small>本次用量 · {result.tokens.toLocaleString()} tokens</small>}
    <div className="kb-row">
      <button className="subtle" onClick={follow}><MessagesSquare size={16}/>追问</button>
      <button className="kb-link" onClick={copy}><Copy size={15}/>复制结果与来源</button>
    </div>
  </section>;
}

export default function Knowledge({ visible, api, token, model, saved, toggle, open, notify, collected, collect, library, Landscape }) {
  const [stats, setStats] = useState(null);
  const [syncError, setSyncError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [filters, setFilters] = useState(defaults);
  const [question, setQuestion] = useState("");
  const [previous, setPrevious] = useState("");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const input = useRef(null);
  const revision = useRef(0);
  useEffect(() => {
    if (!visible || !token) return;
    const request = ++revision.current;
    setSyncError("");
    api("knowledge").then(data => {
      if (request === revision.current) setStats(data);
    }).catch(e => {
      if (request === revision.current) setSyncError(e.message);
    });
    return () => { revision.current++; };
  }, [visible, token, refresh, collected, api]);

  function focus(text, context = "") {
    setQuestion(text);
    setPrevious(context);
    setError("");
    input.current?.focus();
    input.current?.scrollIntoView({ block: "center" });
  }
  function clear() {
    setResult(null);
    setFilters(defaults);
    focus("");
  }
  async function submit(e) {
    e.preventDefault();
    const query = question.trim();
    if (!query || !token || busy) return;
    setBusy(true);
    setError("");
    try {
      const data = await api("knowledge", { ...filters, question: query, limit: 8, previous: previous || undefined,
        previousIds: previous ? result.hits.map(hit => hit.id) : undefined }, token);
      revision.current++;
      setStats(data.stats);
      setSyncError("");
      setResult({ ...data, question: query, filters, previous });
      setPrevious("");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!visible) return null;
  const empty = stats?.papers === 0;
  return <div className="kb">
    <section className="hero kb-banner">
      <Landscape/>
      <div className="copy">
        <div className="kicker"><span/> KNOWLEDGE BASE</div>
        <h1>论文知识库</h1>
        <p>从已采集的论文中查找证据，按引用回到原文。</p>
        <div className="kb-stats">
          {[["已收录论文", stats?.papers], ["可检索片段", stats?.chunks], ["含 PDF 正文", stats?.pdfPapers]].map(([label, count]) =>
            <div key={label}><strong>{count?.toLocaleString() ?? "—"}</strong>{label}</div>)}
          <button className="kb-link" onClick={library}>浏览论文库 <ChevronRight size={15}/></button>
        </div>
      </div>
    </section>
    {syncError && <p className="kb-notice" role="alert"><CircleAlert size={17}/>知识库同步失败 · {syncError}
      <button className="kb-link" onClick={() => setRefresh(v => v + 1)}><RefreshCw size={14}/>重试</button></p>}
    {empty ? <div className="kb-empty kb-box">
      <FileSearch size={32}/><h2>知识库还没有论文</h2>
      <p>先采集一批论文，再回来搜索摘要和已获取的 PDF 正文。</p>
      <button className="primary" onClick={collect}>去采集论文 <ArrowRight size={15}/></button>
    </div> : <>
      <form className="kb-box kb-form" onSubmit={submit}>
        {previous && <div className="kb-prev">仅查上轮 {result.hits.length} 篇 · {previous}
          <button type="button" className="kb-link" onClick={() => setPrevious("")} disabled={busy}><X size={15}/>取消追问</button>
        </div>}
        <div className="kb-search">
          <Search size={20}/>
          <input ref={input} aria-label="输入问题或关键词" value={question} maxLength={500}
            placeholder={previous ? "可按编号追问，如第 1 篇用了什么方法？" : "输入问题或关键词，如智能体记忆"}
            onChange={e => setQuestion(e.target.value)} disabled={busy}/>
          {(question || previous || result || error) && <button disabled={busy} className="icon" type="button"
            aria-label="清空问题和筛选条件" title="清空问题和筛选条件" onClick={clear}><X size={17}/></button>}
          <button className="primary" disabled={busy || !token || !question.trim()}>
            {busy ? <LoaderCircle className="spin" size={17}/> : filters.ai ? <Sparkles size={16}/> : null}
            {busy ? "处理中" : filters.ai ? "提问" : "检索"}
          </button>
        </div>
        <fieldset disabled={busy} className="kb-row kb-options" aria-label="检索选项">
          <select aria-label="论文发表时间" value={filters.days} onChange={e => setFilters({...filters, days: Number(e.target.value)})}>
            {[0, 7, 30, 90].map(d => <option value={d} key={d}>{range(d)}</option>)}
          </select>
          <select aria-label="证据来源" value={filters.kind} onChange={e => setFilters({...filters, kind: e.target.value})}>
            {Object.entries(kinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          <label><input type="checkbox" checked={filters.saved} onChange={e => setFilters({...filters, saved: e.target.checked})}/>仅收藏</label>
          <label className="kb-right"><input type="checkbox" checked={filters.ai} onChange={e => setFilters({...filters, ai: e.target.checked})}/>
            <Sparkles size={15}/> DeepSeek 证据问答
          </label>
        </fieldset>
        <small>{filters.ai ? "提交后会将问题、上一个问题（追问时）及命中的论文标题和片段发送到 DeepSeek" + (model ? "（" + model + "）" : "") + "，可能产生 API 费用。请对照引文核实模型解读。"
          : "当前仅在本地检索。勾选证据问答后，可让 DeepSeek 根据命中片段回答并标明出处。"}</small>
      </form>
      <div role="status">
        {error && <p className="kb-notice"><CircleAlert size={17}/>{error}{result && " 下方仍为上次检索结果。"}</p>}
        {busy && <p className="kb-activity"><LoaderCircle className="spin" size={17}/>{filters.ai ? "正在查找本地证据并生成回答…" : "正在检索本地知识库…"}</p>}
      </div>
      {!result && !busy && <section className="kb-suggest">
        <h2>试试这些问题</h2>
        <div>{examples.map(([label, text]) => <button key={label} className="kb-box" onClick={() => focus(text)}>
          <span>{label}<ArrowUpRight size={16}/></span>{text}
        </button>)}</div>
      </section>}
      {result && !busy && <>
        {!!result.hits.length && result.warning && <p role="status" className="kb-notice"><CircleAlert size={17}/>{result.warning}</p>}
        {!result.hits.length ? <div className="kb-empty kb-box" role="status">
          <FileSearch size={30}/><h2>未找到相关证据</h2>
          <p>{result.warning || result.answer || "请更换关键词或扩大检索范围。"}</p>
          <div className="kb-row">
            <button className="subtle" onClick={() => {setFilters(defaults); focus(result.question);}}>重置筛选</button>
            <button className="kb-link" onClick={collect}>去采集论文 <ArrowRight size={14}/></button>
          </div>
        </div> : <div className="kb-results">
          <Answer result={result} follow={() => focus("", result.question)} notify={notify}/>
          <section>
            <div className="kb-row kb-head" role="status">
              <h2>原文证据</h2><small>{result.hits.length} 条 · 按相关性排序</small>
            </div>
            {result.hits.map((hit, i) => <Evidence key={hit.id + "-" + i} index={i + 1} hit={hit}
              open={open} saved={saved.includes(hit.id)} toggle={toggle}/>)}
          </section>
        </div>}
      </>}
    </>}
  </div>;
}
