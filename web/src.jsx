import React, { useState, useEffect, useMemo, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Bookmark,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Download,
  ExternalLink,
  History,
  LoaderCircle,
  Play,
  Search,
  Settings2,
  SlidersHorizontal,
  Terminal,
  TriangleAlert,
  X,
  LibraryBig,
  LayoutDashboard,
  ScrollText,
  MessagesSquare,
  RadioTower,
  BookOpenText,
} from "lucide-react";
import "./style.css";
import Research from "./Research.jsx";
import Signals from "./Signals.jsx";
import "./studio.css";
import Knowledge, { paperVersion } from "./Knowledge.jsx";

const api = async (path, body, token) => {
  const r = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Paper-Token": token },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  const data = await r.json();
  if (!r.ok) throw Error(data.error || "请求失败");
  return data;
};
const stamp = (t, full = false) =>
  t
    ? new Date(t * 1000)
        .toLocaleString("sv-SE", {
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        })
        .replace("−", "-").slice(full?0:5)
    : "—";
const elapsed = (t) =>
  t < 60 ? Math.max(0, Math.round(t)) + " 秒" : Math.floor(t / 60) + " 分 " + Math.round(t % 60) + " 秒";
const defaultCfg = { days: 7, limit: 50, ai: true, legacy: false };
const tabs = ["论文采集", "论文库", "采集记录", "研究助手", "信号源", "知识库"];
const statuses = {
  collecting: "采集中",
  collected: "已完成",
  verified: "验收通过",
  diagnosing: "诊断中",
  needs_review: "待复核",
  awaiting_approval: "待确认修复",
  rejected: "已拒绝",
  verification_failed: "验收失败",
  error: "诊断失败",
  applying: "验证中",
  interrupted: "已中断",
  step_limit: "已暂停",
  budget_exceeded: "已暂停",
  diagnosed_no_patch: "已分析",
  rolled_back: "已回退",
};
const good = (s) => ["collected", "verified"].includes(s?.status);
const options = ["全部领域", "人工智能", "机器学习", "自然语言处理", "计算机视觉"];
const tags = ["", "cs.AI", "cs.LG", "cs.CL", "cs.CV"];
const trimAuthors = (a) => a.slice(0, 3).join(", ") + (a.length > 3 ? " 等 " + a.length + " 位作者" : "");
function Landscape() {
  const layers = [
    [138, 29, 0.2, "#c4dcc8"],
    [160, 34, 1.2, "#a9cdb7"],
    [178, 37, 2.5, "#80b399"],
    [204, 39, 3.8, "#518e77"],
    [225, 34, 4.2, "#286c59"],
    [250, 32, 4.9, "#185241"],
  ];
  return (
    <svg className="scene" viewBox="0 0 820 240" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
      <defs>
        <linearGradient id="sky" x1="0%" y1="40%" x2="100%" y2="10%">
          <stop stopColor="#e9f1e6" />
          <stop offset=".62" stopColor="#e1eddf" />
          <stop offset="1" stopColor="#cbe3d4" />
        </linearGradient>
        <linearGradient id="haze">
          <stop stopColor="#e9f1e6" />
          <stop offset=".2" stopColor="#e9f1e6" stopOpacity=".86" />
          <stop offset=".66" stopColor="#e9f1e6" stopOpacity="0" />
        </linearGradient>
        <filter id="grain">
          <feTurbulence type="fractalNoise" baseFrequency=".65" numOctaves="3" stitchTiles="stitch" />
        </filter>
      </defs>
      <rect width="820" height="240" fill="url(#sky)" />
      <circle cx="623" cy="105" r="66" fill="#faf3c9" opacity=".94" />
      <g fill="none" stroke="#f9fcf1" strokeWidth="1.3" opacity=".7">
        <path d="M451 86q55-5 110 0m-79 5h117M682 60q22-4 103 0m-47 6h55M328 116h118" />
      </g>
      {layers.map(([base, amp, phi, color], i) => {
        let d = "M0 260 ";
        for (let x = 0; x <= 824; x += 2) {
          let y =
            base +
            amp *
              (Math.sin(x * 0.009 + phi) * 0.56 +
                Math.cos(x * 0.024 + phi * 4) * 0.19 +
                Math.sin(x * 0.055 + i) * 0.06) +
            Math.sin(x * 0.22 + i) * 1.5 +
            Math.cos(x * 0.71 + i) * 0.8 +
            Math.sin(x * 0.143 + 4 * i) * 1.2 -
            Math.max(0, x - 650) * (0.28 + i * 0.017) +
            Math.max(0, 490 - x) * 0.14;
          d += "L" + x + " " + y.toFixed(1) + " ";
        }
        return <path key={i} d={d + "V260Z"} fill={color} />;
      })}
      <rect
        width="820"
        height="240"
        filter="url(#grain)"
        opacity=".115"
        style={{ mixBlendMode: "multiply" }}
      />
      <rect width="820" height="240" fill="url(#haze)" />
      <path
        d="M110 216 C233 216 370 201 421 147 C453 112 391 99 382 135 C370 190 498 150 550 98"
        fill="none"
        stroke="#38725a"
        strokeWidth="1.55"
        strokeDasharray="5 6"
        strokeLinecap="round"
      />
      <g transform="translate(515 42) rotate(-8 60 42)">
        <path d="M0 30 120 0 44 51Z" fill="#fffef8" />
        <path d="M44 51 120 0 49 76Z" fill="#7fae9c" />
        <path d="M49 76 63 56 120 0Z" fill="#356e5f" />
        <path d="M120 0 83 78 55 53Z" fill="#fffef7" />
        <path d="M0 30 120 0 44 51Z" fill="none" stroke="#729888" strokeWidth=".55" />
      </g>
      <g fill="none" stroke="#447a64" strokeWidth="1.8" strokeLinecap="round">
        <path d="M694 80q5-2 10 3q2-6 8-7M724 94q6-2 9 2q3-5 7-6M750 67q4-2 7 1q2-4 6-5" />
      </g>
    </svg>
  );
}
function Modal({ title, onClose, children, wide = false }) {
  const ref = useRef();
  useEffect(() => {
    ref.current.showModal();
    return () => ref.current?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      onCancel={onClose}
      className={wide ? "wide" : ""}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
    >
      <section>
        <header>
          <h2>{title}</h2>
          <button className="icon" aria-label="关闭" onClick={onClose}>
            <X />
          </button>
        </header>
        {children}
      </section>
    </dialog>
  );
}
function Settings({ config, onSave, close, model }) {
  const [v, set] = useState(config);
  return (
    <Modal title="采集设置" onClose={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave(v);
        }}
      >
        <h4>论文来源</h4>
        <div className="switch">
          {["arXiv 公开论文", "信号源作者"].map((n, i) => (
            <button
              key={i}
              type="button"
              className={v.legacy === !!i ? "chosen" : ""}
              onClick={() => set({ ...v, legacy: !!i })}
            >
              {n}
            </button>
          ))}
        </div>
        {v.legacy ? (
          <p className="hint">
            运行原有信号源脚本，按名单匹配最近 7
            天的论文。沿用原程序的分类和数量限制，支持结果检查与故障分析。
          </p>
        ) : (
          <>
            <p className="hint">涵盖人工智能、机器学习和自然语言处理，按 UTC 提交日期筛选，不限制作者。</p>
            <div className="inputs">
              {[
                ["days", "最近天数", 31],
                ["limit", "采集上限（篇）", 500],
              ].map(([k, t, n]) => (
                <label key={k}>
                  {t}
                  <input
                    type="number"
                    min="1"
                    max={n}
                    required
                    value={v[k]}
                    onChange={(e) => set({ ...v, [k]: e.target.value === "" ? "" : Number(e.target.value) })}
                  />
                </label>
              ))}
            </div>
            <p className="hint">
              主接口不可用时，尝试从 Hugging Face Daily Papers 补充精选论文，可能无法覆盖全部分类。
            </p>
          </>
        )}
        <label className="toggle">
          <span>
            异常时自动分析 <small>{model}</small>
          </span>
          <input type="checkbox" checked={v.ai} onChange={(e) => set({ ...v, ai: e.target.checked })} />
        </label>
        <p className="hint">
          正常采集不调用模型。异常时会发送错误摘要，内置采集器的代码故障也会发送程序副本与日志片段。修复前需你确认。
        </p>
        <footer>
          <button type="button" className="plain" onClick={() => set(defaultCfg)}>
            恢复默认
          </button>
          <button className="primary">保存设置</button>
        </footer>
      </form>
    </Modal>
  );
}
function Papers({ rows, saved, toggle, open, library, loading, run, notify }) {
  const [q, setQ] = useState(""),
    [topic, setTopic] = useState(0),
    [only, setOnly] = useState(false),
    [page, setPage] = useState(0),
    [exporting, setExport] = useState(false);
  const list = useMemo(
    () =>
      rows.filter(
        (p) =>
          (!only || saved.includes(p.id)) &&
          (!topic || p.categories.includes(tags[topic])) &&
          [p.title, ...p.authors, p.id, p.abstract].join(" ").toLowerCase().includes(q.trim().toLowerCase()),
      ),
    [rows, q, topic, only, saved],
  );
  useEffect(() => setPage(0), [q, topic, only, run?.id]);
  const per = 10,
    total = Math.max(1, Math.ceil(list.length / per)),
    current = Math.min(page, total - 1);
  return (
    <section className="card papers">
      <div className="card-title">
        <div className="line">
          <h2>{library ? "全部论文" : "采集结果"}</h2>
          <span className="number">{list.length}</span>
        </div>
        <div className="line controls">
          {library && (
            <button className={"subtle " + (only ? "selected" : "")} onClick={() => setOnly(!only)}>
              <Bookmark size={16} fill={only ? "currentColor" : "none"} />
              仅收藏
            </button>
          )}
          {!library && run?.files?.length > 0 && (
            <div
              className="export"
              onBlur={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget)) setExport(false);
              }}
            >
              <button className="subtle" onClick={() => setExport(!exporting)}>
                <Download size={16} />
                导出
                <ChevronDown size={14} />
              </button>
              {exporting && (
                <div className="dropdown">
                  {run.files.map((ext) => (
                    <a
                      href={"/api/run/" + run.id + "/" + ext}
                      key={ext}
                      download
                      onClick={() => {
                        setExport(false);
                        notify("已请求下载");
                      }}
                    >
                      {ext === "md" ? "检查报告" : ext.toUpperCase() + " 文件"}
                      <ArrowDownToLine size={15} />
                    </a>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      <div className="filters">
        <label className="search">
          <Search size={17} />
          <input
            aria-label="搜索论文"
            placeholder="搜索标题、作者、关键词…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          {q && (
            <button className="icon small" aria-label="清除搜索" onClick={() => setQ("")}>
              <X />
            </button>
          )}
        </label>
        <label className="field">
          <SlidersHorizontal size={15} />
          <select aria-label="筛选领域" value={topic} onChange={(e) => setTopic(Number(e.target.value))}>
            {options.map((o, i) => (
              <option key={o} value={i}>
                {o}
              </option>
            ))}
          </select>
          <ChevronDown size={14} />
        </label>
      </div>
      {loading ? (
        <div className="empty">
          <LoaderCircle className="spin" />
          正在读取论文…
        </div>
      ) : !list.length ? (
        <div className="empty">
          <BookOpen />
          {q || topic || only
            ? "没有符合筛选条件的论文"
            : run?.kind === "running"
              ? "采集完成后，论文会出现在这里"
              : "暂时没有可浏览的论文"}
          {(!!q || topic > 0 || only) && (
            <button
              onClick={() => {
                setQ("");
                setTopic(0);
                setOnly(false);
              }}
            >
              重置筛选
            </button>
          )}
        </div>
      ) : (
        list.slice(current * per, (current + 1) * per).map((p) => (
          <article key={p.id}>
            <div className="paperBody">
              <button className="paperTitle" onClick={() => open(p)}>
                {p.title}
              </button>
              <p className="author">{trimAuthors(p.authors)}</p>
              <div className="meta">
                {p.categories.slice(0, 3).map((c) => (
                  <span key={c} className={"tag " + c.replace(".", "")}>
                    {c}
                  </span>
                ))}
                {p.source !== "arXiv API" && <span className="tag">{p.source}</span>}
                <time>{p.published.slice(0, 10)}</time>
              </div>
            </div>
            <div className="articleActions">
              <button
                aria-label={saved.includes(p.id) ? "取消收藏" : "收藏论文"}
                title="收藏"
                className={"icon " + (saved.includes(p.id) ? "marked" : "")}
                onClick={() => toggle(p)}
              >
                <Bookmark fill={saved.includes(p.id) ? "currentColor" : "none"} />
              </button>
              <a
                className="icon"
                title="打开 arXiv 原文"
                href={"https://arxiv.org/abs/" + p.id}
                target="_blank"
                rel="noreferrer"
              >
                <ArrowUpRight />
              </a>
            </div>
          </article>
        ))
      )}
      {list.length > 0 && (
        <footer className="pagination">
          <span>共 {list.length} 篇论文</span>
          <div className="line">
            <button className="icon" disabled={!current} onClick={() => setPage(current - 1)}>
              <ChevronLeft />
            </button>
            {current + 1} / {total}
            <button className="icon" disabled={current + 1 >= total} onClick={() => setPage(current + 1)}>
              <ChevronRight />
            </button>
          </div>
        </footer>
      )}
    </section>
  );
}
function RunPanel({ run, job, open, all, go }) {
  const busy = job.running && (!run || job.id === run.id),
    hasProblem = run && !good(run) && !busy;
  const items = [
    ["准备采集", run?.legacy ? "信号源作者名单" : "arXiv 公开论文"],
    ["获取论文", run?.metrics?.scanned ? "已读取 " + run.metrics.scanned + " 条记录" : run?.label],
    ["结果检查", good(run) ? "数据完整性检查通过" : run?.label],
  ];
  return (
    <aside>
      <section className="card summary">
        <div className="card-title">
          <h2>运行概览</h2>
          <span className={"pill " + (busy ? "busy" : hasProblem ? "bad" : "")}>
            {busy ? (
              <LoaderCircle size={14} className="spin" />
            ) : hasProblem ? (
              <CircleAlert size={14} />
            ) : (
              <span className="dot" />
            )}
            {busy ? "运行中" : statuses[run?.status] || "待采集"}
          </span>
        </div>
        {!run && !busy ? (
          <div className="empty">开始采集后查看运行进度</div>
        ) : (
          <>
            <div className="stat">
              <div>
                <small>采集论文</small>
                <strong>
                  {run?.count ?? 0}
                  <em>篇</em>
                </strong>
              </div>
              <div>
                <small>运行耗时</small>
                <strong>
                  {elapsed(
                    (busy ? Date.now() / 1000 : run?.updated || 0) - (busy ? job.started : run?.started || 0),
                  )}
                </strong>
              </div>
            </div>
            <div className="timeline">
              {items.map(([a, b], i) => {
                let done = good(run) || (i === 0 && !!run) || (i === 1 && run?.count > 0);
                return (
                  <div key={i} className="step">
                    {done ? (
                      <CircleCheck size={18} className="checked" />
                    ) : busy ? (
                      <LoaderCircle size={18} className="spin" />
                    ) : (
                      <CircleAlert size={18} className="warn" />
                    )}
                    <div>
                      <b>{a}</b>
                      <small>{busy && i > 0 ? (i === 1 ? "正在同步论文…" : "等待采集结果") : b}</small>
                    </div>
                  </div>
                );
              })}
            </div>
            {busy && (
              <div className="stream">
                {run?.log?.trim().split("\n").slice(-2).join("\n") || "正在准备任务…"}
              </div>
            )}
            {hasProblem && <p className="advice">{run?.error || run?.issues?.[0] || run?.advice}</p>}
            <button
              className={"runDetail " + (hasProblem ? "problem" : "")}
              disabled={!run}
              onClick={() => open(run.id)}
            >
              <Terminal size={17} />
              {hasProblem ? "查看诊断与修复" : "查看运行日志"}
              <ChevronRight size={16} />
            </button>
          </>
        )}
      </section>
      <section className="card recent">
        <div className="card-title">
          <h2>最近采集</h2>
          <button className="plain" onClick={go}>
            全部
            <ArrowRight size={15} />
          </button>
        </div>
        {all.slice(0, 4).map((s) => (
          <button className="recentRow" key={s.id} onClick={() => open(s.id)}>
            {good(s) ? <CircleCheck size={16} className="positive" /> : <Activity size={16} />}
            <span>{stamp(s.started)}</span>
            <b>{s.count} 篇</b>
            <ChevronRight size={15} />
          </button>
        ))}
        {!all.length && <p className="hint">暂无历史记录</p>}
      </section>
    </aside>
  );
}
function RunModal({ run: r, close, act, working, showResults }) {
  const [confirm, setConfirm] = useState(""),
    [feedback, setFeedback] = useState("");
  const labels = {
    approve: "确认修复并重跑",
    reject: "拒绝方案",
    rollback: "回退修改",
    resume: "继续诊断",
    verify: "重新验收",
  };
  if (!r) return null;
  return (
    <Modal title="运行详情" onClose={close} wide>
      <div className="detail">
        <div className="detailHead">
          <strong>
            {r.label} · {r.count} 篇
          </strong>
          <span>{stamp(r.started, true)}</span>
        </div>
        <p className="hint">
          {r.config.start_date} 至 {r.config.end_date} UTC · {r.legacy ? "信号源作者" : "arXiv"} ·{" "}
          {statuses[r.status] || r.status}
        </p>
        {r.issues.map((s, i) => (
          <p className="advice" key={i}>
            {s}
          </p>
        ))}
        <p className="pre">{r.advice}</p>
        {r.diagnosis && <p className="pre">{r.diagnosis}</p>}
        {r.error && <p className="advice">{r.error}</p>}
        {r.model && (
          <p className="hint">
            诊断模型 {r.model} · {r.steps} 轮
          </p>
        )}
        <h4>运行日志</h4>
        <pre>{r.log || "等待采集器输出…"}</pre>
        {r.tests && (
          <>
            <h4>
              隔离检查 · {r.tests.passed_count || 0}/{r.tests.total || 6} 通过
            </h4>
            <p>{r.tests.error}</p>
            {r.tests.tests
              ?.filter((t) => !t.passed)
              .map((t) => (
                <p key={t.name}>
                  {t.name} · {t.error}
                </p>
              ))}
          </>
        )}
        {r.proposal && (
          <>
            <h4>修复建议</h4>
            <p className="pre">{r.proposal.diagnosis}</p>
            <pre>
              {r.proposal.diff.split("\n").map((l, i) => (
                <div key={i} className={l.startsWith("+") ? "plus" : l.startsWith("-") ? "minus" : ""}>
                  {l || " "}
                </div>
              ))}
            </pre>
            <input
              className="feedback"
              value={feedback}
              placeholder="拒绝时可填写修改意见"
              maxLength={500}
              onChange={(e) => setFeedback(e.target.value)}
            />
          </>
        )}
        {confirm ? (
          <>
            <p className="advice">
              {confirm === "rollback"
                ? "将恢复修改前的采集器版本。"
                : "将应用到任务副本，隔离测试通过后联网重跑，主源验收通过才启用。"}
            </p>
            <footer>
              <button onClick={() => setConfirm("")}>取消</button>
              <button
                className="primary"
                disabled={working}
                onClick={() => {
                  act(confirm, r, feedback);
                  setConfirm("");
                }}
              >
                {labels[confirm]}
              </button>
            </footer>
          </>
        ) : (
          <footer className="multi">
            <button className="subtle" onClick={() => showResults(r.id)}>
              查看本次结果
            </button>
            {r.files.includes("md") && (
              <a className="subtle" download href={"/api/run/" + r.id + "/md"}>
                下载报告
              </a>
            )}
            {r.proposal && (
              <>
                <button className="subtle" disabled={working} onClick={() => act("reject", r, feedback)}>
                  拒绝方案
                </button>
                <button className="primary" disabled={working} onClick={() => setConfirm("approve")}>
                  审阅并应用
                </button>
              </>
            )}
            {r.canResume && !r.proposal && !["verified", "rolled_back", "applying"].includes(r.status) && (
              <button disabled={working} onClick={() => act("resume", r)} className="primary">
                继续诊断
              </button>
            )}
            {["applying", "verification_failed"].includes(r.status) && (
              <button disabled={working} className="subtle" onClick={() => act("verify", r)}>
                重新验收
              </button>
            )}
            {r.canRollback && !r.proposal && r.status !== "applying" && (
              <button className="subtle" disabled={working} onClick={() => setConfirm("rollback")}>
                回退修改
              </button>
            )}
          </footer>
        )}
      </div>
    </Modal>
  );
}

function App() {
  const [tab, setTab] = useState(location.hash === "#knowledge" ? 5 : 3),
    [draft, setDraft] = useState(null),
    [state, setState] = useState({ runs: [], job: {}, saved: [] }),
    [selected, select] = useState(""),
    [dialog, setDialog] = useState(""),
    [paper, setPaper] = useState(null);
  const [run, setRun] = useState(null),
    [record, setRecord] = useState(null),
    [rows, setRows] = useState([]),
    [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [toast, setToast] = useState("");
  const [cfg, setCfg] = useState(() => {
    try {
      return { ...defaultCfg, ...JSON.parse(localStorage.getItem("settings") || "{}") };
    } catch {
      return defaultCfg;
    }
  });
  const timer = useRef(),
    revision = useRef(0);
  function notify(t) {
    setToast(t);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(""), 2600);
  }
  const { runs, job, saved, model } = state;
  useEffect(() => {
    if (tab === 5) window.history.replaceState(null, "", "#knowledge");
    else if (location.hash === "#knowledge") window.history.replaceState(null, "", location.pathname + location.search);
  }, [tab]);
  const active =
    runs.find((x) => x.id === selected) || runs.find((x) => x.id === job.id && job.running) || runs[0];
  const modalId = dialog.startsWith("run/") ? dialog.slice(4) : "";
  const running = busy || !!job.running;
  async function sync() {
    const n = ++revision.current;
    try {
      const data = await api("state");
      if (n === revision.current) {
        setState(data);
        setError(data.job.error || "");
      }
    } catch {
      setError("本地服务连接失败，请重新打开网页助手。");
    }
  }
  useEffect(() => {
    sync();
    let id = setInterval(sync, job.running ? 1100 : 6500);
    return () => clearInterval(id);
  }, [job.running]);
  useEffect(() => {
    let cancel = false;
    if (!active) {
      setRun(null);
      return;
    }
    api("run/" + active.id)
      .then((data) => {
        if (!cancel) setRun(data);
      })
      .catch((e) => setError(e.message));
    return () => {
      cancel = true;
    };
  }, [active?.id, active?.updated, job.running ? state : null, job.finished]);
  useEffect(() => {
    let cancel = false;
    if (!modalId) {
      setRecord(null);
      return;
    }
    api("run/" + modalId)
      .then((data) => {
        if (!cancel) setRecord(data);
      })
      .catch((e) => setError(e.message));
    return () => {
      cancel = true;
    };
  }, [modalId, job.running ? state : null, job.finished, runs.find((x) => x.id === modalId)?.updated]);
  useEffect(() => {
    let cancel = false;
    if (tab >= 2) return;
    if (tab === 0 && !active) {
      setRows([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    api(tab === 1 ? "library" : "run/" + active.id + "/papers")
      .then((data) => {
        if (!cancel) setRows(data);
      })
      .catch((e) => setError(e.message))
      .finally(() => {
        if (!cancel) setLoading(false);
      });
    return () => {
      cancel = true;
    };
  }, [tab, active?.id, active?.status, active?.count, job.finished]);
  async function action(name, r, feedback) {
    if (running) return;
    setBusy(true);
    try {
      const res = await api(
        name,
        name === "start" ? cfg : { id: r.id, proposal: r.proposal?.id, feedback },
        state.token,
      );
      select(res.id);
      setTab(0);
      setDialog("");
      setRows([]);
      setState((s) => ({ ...s, job: res }));
      setError("");
      await sync();
      notify(name === "start" ? "已启动采集任务" : "操作已提交");
      window.scrollTo(0, 0);
    } catch (e) {
      notify(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function toggle(p) {
    try {
      const result = await api("bookmark", { id: p.id, saved: !saved.includes(p.id) }, state.token);
      setState((s) => ({ ...s, saved: result.saved }));
      notify(result.saved.includes(p.id) ? "已收藏到论文库" : "已取消收藏");
    } catch (e) {
      notify(e.message);
    }
  }
  const open = (id) => setDialog("run/" + id),
    close = () => setDialog("");
  const current = run?.id === active?.id ? run : null;
  const displaying =
    job.running && job.action === "start" && job.id !== active?.id && !runs.some((x) => x.id === job.id);
  const nav = (i) => {
    setTab(i);
    select("");
    window.scrollTo(0, 0);
  };
  return (
    <>
      <header className="top">
        <div className="wrap bar">
          <button className="brand" onClick={() => nav(3)}>
            <img width="34" src="/pilot.svg" />
            PaperPilot
          </button>
          <nav>
            {[3,5,4,1,0,2].map((i) => {
              const t = tabs[i];
              const Icon = [LayoutDashboard, LibraryBig, History, MessagesSquare, RadioTower, BookOpenText][i];
              return (
                <button className={tab === i ? "active" : ""} key={t} onClick={() => nav(i)}>
                  <Icon size={17} />
                  {t}
                </button>
              );
            })}
          </nav>
          <div className="online">
            <span className={"dot " + (!state.token || error ? "off" : "")} />
            {!state.token ? "连接中" : error ? "检查服务" : "本地运行中"}
          </div>
        </div>
      </header>
      <main className="wrap">
        {error && (
          <div className="advice global">
            <TriangleAlert size={18} />
            {error}
            <button onClick={() => setError("")}>关闭</button>
          </div>
        )}
        <div hidden={tab !== 3}>
          <Research visible={tab === 3} api={api} token={state.token} Modal={Modal} notify={notify}
            Landscape={Landscape} stamp={stamp} draft={draft} clearDraft={() => setDraft(null)}
            saved={saved} toggle={toggle} signals={() => nav(4)}/>
        </div>
        {tab === 4 && <Signals api={api} token={state.token} Modal={Modal} notify={notify} ask={v => { setDraft(v); nav(3); }}/>}
        <div hidden={tab !== 5}>
          <Knowledge visible={tab === 5} api={api} token={state.token} model={model}
            saved={saved} toggle={toggle} open={setPaper} notify={notify} collected={job.finished}
            collect={() => nav(0)} library={() => nav(1)} Landscape={Landscape} />
        </div>
        {tab === 0 && (
          <>
            <section className="hero">
              <Landscape />
              <div className="copy">
                <div className="kicker">
                  <span /> PAPER COLLECTION
                </div>
                <h1>论文采集工作台</h1>
                <p>
                  {cfg.legacy
                    ? "信号源作者 · 按原脚本匹配论文"
                    : "arXiv  ·  最近 " + cfg.days + " 天  ·  最多 " + cfg.limit + " 篇"}
                  <i />
                  {cfg.ai ? "自动故障诊断" : "仅本地检查"}
                </p>
                <div className="line">
                  <button
                    className="primary"
                    disabled={running || !state.token}
                    onClick={() => action("start")}
                  >
                    {running ? (
                      <LoaderCircle className="spin" size={17} />
                    ) : (
                      <Play size={16} fill="currentColor" />
                    )}
                    {running ? "任务运行中" : "开始采集"}
                  </button>
                  <button className="settings" onClick={() => setDialog("settings")}>
                    <Settings2 size={17} />
                    采集设置
                  </button>
                </div>
              </div>
            </section>
            {selected && active && active.id !== runs[0]?.id && (
              <button className="back" onClick={() => select("")}>
                <ArrowLeft size={15} />
                返回最新结果 · 正在查看 {stamp(active.started, true)}
              </button>
            )}
            <div className="grid">
              <Papers
                key={active?.id || "run"}
                rows={displaying ? [] : rows}
                saved={saved}
                toggle={toggle}
                open={setPaper}
                loading={loading || displaying}
                run={displaying ? null : current}
                notify={notify}
              />
              <RunPanel
                run={displaying ? null : current}
                job={job}
                open={open}
                all={runs}
                go={() => nav(2)}
              />
            </div>
          </>
        )}
        {tab === 1 && (
          <>
            <div className="pageTitle">
              <h1>论文库</h1>
              <p>汇总所有采集记录，按 arXiv 编号去重。已收藏 {saved.length} 篇。
                <button className="kb-link" onClick={() => nav(5)}>去知识库检索证据 <ArrowRight size={14} /></button>
              </p>
            </div>
            <Papers
              key="library"
              library
              rows={rows}
              saved={saved}
              toggle={toggle}
              open={setPaper}
              loading={loading}
              notify={notify}
            />
          </>
        )}
        {tab === 2 && (
          <>
            <div className="pageTitle">
              <h1>运行历史</h1>
              <p>查看每次采集的结果、检查报告和修复记录。</p>
            </div>
            <section className="card history">
              {runs.map((r) => (
                <button key={r.id} onClick={() => open(r.id)}>
                  <div className="historyIcon">
                    <ScrollText size={20} />
                  </div>
                  <div className="historyName">
                    <b>{r.legacy ? "信号源作者" : "arXiv 论文采集"}</b>
                    <small>{stamp(r.started, true)}</small>
                  </div>
                  <span className="historyDates">
                    {r.config.start_date} 至 {r.config.end_date}
                  </span>
                  <b>{r.count} 篇</b>
                  <span className={"pill " + (good(r) ? "" : "bad")}>{statuses[r.status] || r.status}</span>
                  <ChevronRight size={17} />
                </button>
              ))}
              {!runs.length && (
                <div className="empty">
                  <History />
                  暂无运行记录
                </div>
              )}
            </section>
          </>
        )}
      </main>
      {dialog === "settings" && (
        <Settings
          config={cfg}
          model={model}
          close={close}
          onSave={(v) => {
            setCfg(v);
            localStorage.setItem("settings", JSON.stringify(v));
            close();
            notify("采集设置已保存");
          }}
        />
      )}
      {record && record.id === modalId && (
        <RunModal
          run={record}
          working={running}
          act={action}
          close={close}
          showResults={(id) => {
            select(id);
            setTab(0);
            close();
            window.scrollTo(0, 0);
          }}
        />
      )}
      {paper && (
        <Modal title="论文详情" onClose={() => setPaper(null)} wide>
          <div className="detail">
            <h3>{paper.title}</h3>
            <p className="hint">{paper.authors.join(", ")}</p>
            <div className="meta">
              <span>{paper.source}</span>
              <span>{paper.published.slice(0, 10)}</span>
              {paper.categories.map((c) => (
                <span className="tag" key={c}>
                  {c}
                </span>
              ))}
            </div>
            <h4>摘要</h4>
            <p className="abstract">{paper.abstract}</p>
            <footer>
              <button className="subtle" onClick={() => {
                setDraft({question:"请精读 arXiv " + paper.id + "，梳理方法、关键结果和局限。", mode:"paper",source:"library",depth:"full",budget:1});
                setPaper(null);
                nav(3);
              }}>分析论文</button>
              <button className="subtle" onClick={() => toggle(paper)}>
                <Bookmark size={16} fill={saved.includes(paper.id) ? "currentColor" : "none"} />
                {saved.includes(paper.id) ? "已收藏" : "收藏论文"}
              </button>
              <a
                className="primary"
                href={"https://arxiv.org/abs/" + paperVersion(paper)}
                target="_blank"
                rel="noreferrer"
              >
                打开原文
                <ExternalLink size={15} />
              </a>
            </footer>
          </div>
        </Modal>
      )}
      {toast && (
        <div role="status" className="toast">
          {toast}
        </div>
      )}
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
