"""Local, durable research runs with explicit human review and incremental discovery."""

import csv
import io
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from .analysis_agents import analyze
from .dispatcher import ModelSession, plan_request, validate
from .feeds import SITES, get_ids, match_site, public_ids, read_list, trending
from .network import Network, references_fallback
from .retrieval import CN, PID, Retriever, identity_choices, norm, references
from .storage import new_id, write_json


def encoded(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def export(data, ext):
    if ext == "json":
        return encoded(data).encode()
    if ext == "md":
        return data["result"]["markdown"].encode("utf-8")
    out = io.StringIO(newline="")
    fields = [
        "id",
        "title",
        "published",
        "authors",
        "affiliations",
        "url",
        "window",
        "version",
        "source",
        "evidence",
        "score",
        "method",
        "result",
        "limitation",
        "ai",
        "depth",
        "location",
        "quote",
        "abstract",
    ]
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    cards = {c["id"]: c for c in data["result"]["cards"]}
    rank = {c["id"]: c for c in data["result"]["ranking"]}
    for p in data["papers"]:
        row = {**p, **cards.get(p["id"], {}), "score": rank.get(p["id"], {}).get("score", "")}

        def safe(v):
            s = "; ".join(map(str, v)) if isinstance(v, list) else str(v or "") if v != 0 else "0"
            return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s

        writer.writerow({k: safe(row.get(k)) for k in fields})
    return out.getvalue().encode("utf-8-sig")


class Workbench:
    def __init__(self, root, legacy, saved):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.legacy = legacy
        self.saved = saved
        self.after_add = None
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.active = None
        self.finishing = False
        self.unsaved = None
        self.network = Network(root / "network.db")
        with self.db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, started REAL, body TEXT, info TEXT);
            CREATE TABLE IF NOT EXISTS library(id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS config(k TEXT PRIMARY KEY,v TEXT);
            CREATE TABLE IF NOT EXISTS decisions(subject TEXT,pid TEXT,evidence TEXT,PRIMARY KEY(subject,pid));
            """)
            for rid, info in c.execute(
                "SELECT id,info FROM runs WHERE json_extract(info,'$.status')='running'"
            ).fetchall():
                state = json.loads(info)
                state.update(status="failed", error="服务曾中断。可从已缓存的分页和论文卡片重新开始。")
                c.execute("UPDATE runs SET info=? WHERE id=?", (encoded(state), rid))

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.root / "workbench.db", timeout=20)
        try:
            with c:
                yield c
        finally:
            c.close()

    def _flush(self):
        with self.lock:
            if self.unsaved is not None:
                self.save(self.unsaved)
                self.unsaved = None

    def listing(self):
        self._flush()
        with self.db() as c:
            rows = [json.loads(v) for (v,) in c.execute("select info from runs order by started desc")]
        return dict(
            active=self.active,
            runs=[
                {k: r.get(k) for k in ("id", "question", "status", "parent", "started", "mode")} for r in rows
            ],
            configured=bool(os.getenv("DEEPSEEK_API_KEY") or os.getenv("DEEPSEEK_KEY_FILE")),
        )

    def get(self, rid, body=False):
        self._flush()
        with self.db() as c:
            row = c.execute("SELECT info,body FROM runs WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("研究记录不存在")
        if body:
            return json.loads(row[1])
        state = json.loads(row[0])
        if state["status"] == "completed":
            try:
                payload = json.loads((self.root / rid / "report.json").read_text(encoding="utf-8"))
                if (
                    not isinstance(payload, dict)
                    or not isinstance(payload.get("result"), dict)
                    or not isinstance(payload.get("papers"), list)
                ):
                    raise ValueError("invalid report")
                state.update(result=payload["result"], papers=payload["papers"])
            except (OSError, ValueError):
                state.update(status="failed", error="历史报告缺失或损坏，请重试生成新报告。原有记录将保留。")
                self.save(state)
        return state

    def save(self, state):
        with self.db() as c:
            c.execute("UPDATE runs SET info=? WHERE id=?", (encoded(state), state["id"]))

    def library(self):
        records = {p["id"]: p for p in self.legacy()}
        with self.db() as c:
            for pid, data in c.execute("select id,data from library"):
                row = json.loads(data)
                legacy = records.get(pid, {})
                for field in ("title", "abstract", "authors", "categories", "published"):
                    if not row.get(field) and legacy.get(field):
                        row[field] = legacy[field]
                records[pid] = row
        return sorted(records.values(), key=lambda p: p["published"], reverse=True)

    def add(self, papers, ranking=None):
        saved = set(self.saved())
        ratings = {r["id"]: r["score"] for r in ranking or [] if r.get("ai")}
        rows = []
        for p in papers:
            if not re.fullmatch(PID, p["id"]):
                continue
            row = {k: v for k, v in p.items() if k not in ("window", "candidate_for", "saved", "evidence")}
            if p["id"] in ratings:
                row["rating"] = ratings[p["id"]]
            rows.append(row)
        with self.db() as c:
            for p in rows:
                prior = c.execute("SELECT data FROM library WHERE id=?", (p["id"],)).fetchone()
                if prior:
                    old = json.loads(prior[0])
                    # Keep versioned arXiv metadata alongside separate attribution from the index.
                    for key in (
                        "work_id",
                        "bylines",
                        "collection_page",
                        "relation",
                        "repo",
                        "affiliations",
                        "rating",
                    ):
                        if not p.get(key) and old.get(key):
                            p[key] = old[key]
                    if (old.get("updated") or "") > (p.get("updated") or "") or (
                        old.get("abstract") and not p.get("abstract")
                    ):
                        for key in (
                            "abstract",
                            "published",
                            "updated",
                            "title",
                            "version",
                            "categories",
                            "source",
                            "authors",
                        ):
                            if old.get(key):
                                p[key] = old[key]
                    if p.get("bylines") and old.get("bylines") and p["bylines"] != old["bylines"]:
                        p["bylines"] = p["bylines"] + [x for x in old["bylines"] if x not in p["bylines"]]
            c.executemany(
                """INSERT INTO library VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data
                WHERE (json_extract(excluded.data,'$.abstract') != '' OR json_extract(library.data,'$.abstract')='')
                AND (json_extract(excluded.data,'$.updated')>=json_extract(library.data,'$.updated') OR
                json_extract(library.data,'$.updated') IS NULL)""",
                [(p["id"], encoded(p)) for p in rows],
            )
        if rows:
            if self.after_add:
                self.after_add()
            return self.network.discover([dict(p, saved=p["id"] in saved) for p in rows])
        return {"message": "本次没有可新增的 arXiv 论文。", "added": 0}

    def network_action(self, body):
        if body.get("action") == "review_batch":
            run = self.get(body["id"])
            plan = run["plan"]
            chosen = body.get("papers")
            if not isinstance(chosen, list) or not 1 <= len(chosen) <= 100:
                raise ValueError("单次请选择 1 至 100 篇论文")
            allowed = {p["id"] for p in run.get("papers", []) if p["window"] == "pending"}
            evidence = str(body.get("evidence", "")).strip()[:280]
            if not evidence or not plan.get("entity") or not set(chosen) <= allowed:
                raise ValueError("请核对待确认清单并注明依据")
            with self.db() as c:
                c.executemany(
                    "INSERT OR REPLACE INTO decisions VALUES (?,?,?)",
                    [(subject_key(plan), pid, evidence) for pid in chosen],
                )
            return {"message": f"已确认 {len(chosen)} 篇。请点击重试生成更新后的报告。"}
        if body.get("action") == "discover_feed":
            key = body.get("feed")
            messages = []
            if key == "hf":
                batch = trending()
            else:
                if key == "list":
                    ids = get_ids(str(body.get("text", "")))
                    if not ids or len(ids) > 300:
                        raise ValueError("请粘贴含 1 至 300 个 arXiv 编号或链接的公开列表。")
                    refs = {pid: "用户提供的公开链接" for pid in ids}
                elif key in SITES:
                    refs = public_ids(key, self.root / "feeds", messages.append)
                else:
                    raise ValueError("请选择有效渠道。")
                reader = Retriever(self.root / "feeds" / new_id(), lambda _: None, messages.append)
                batch = read_list(reader, refs, 0, self.library(), messages.append)
                for p in batch:
                    p["relation"] = SITES[key][0][0] + " 公开成果页" if key in SITES else "手动导入论文清单"
            result = self.add(batch)
            result["message"] = " ".join([result["message"], *messages])
            return result
        if body.get("action") == "verify":
            run = self.get(body["id"])
            plan = run["plan"]
            pid = body.get("paper")
            if not plan.get("entity") or not any(p["id"] == pid for p in run.get("papers", [])):
                raise ValueError("本次研究中没有此对象或论文")
            decision = body.get("decision")
            if decision not in ("confirm", "exclude", "clear"):
                raise ValueError("请选择核验结果")
            evidence = str(body.get("evidence", "")).strip()[:280]
            if decision == "confirm" and not evidence:
                raise ValueError("请填写论文署名或官方成果页等核验依据")
            key = subject_key(plan)
            with self.db() as c:
                if decision == "clear":
                    c.execute("DELETE FROM decisions WHERE subject=? AND pid=?", (key, pid))
                else:
                    c.execute(
                        "INSERT OR REPLACE INTO decisions VALUES (?,?,?)",
                        (key, pid, evidence if decision == "confirm" else ""),
                    )
            return {"message": "已记录本地核验结果。重试研究即可应用，历史报告保持不变。"}
        if body.get("action") == "scan":
            return self.add(self.library())
        if body.get("action") == "references":
            try:
                result = references(body["id"])
            except RuntimeError as exc:
                result = references_fallback(body["id"])
                if not result:
                    raise RuntimeError(f"{exc} 备用引用索引也未返回结果。") from None
            return self.add(result)
        return self.network.action(body)

    def command(self, op, body):
        with self.lock:
            self._flush()
            if op == "cancel":
                if not self.active or body.get("id") != self.active or self.finishing:
                    raise ValueError("任务已结束")
                self.stop.set()
                return {"id": self.active}
            if self.active:
                raise ValueError("当前正在研究，请稍后重试或停止当前任务")
            old = None
            if op == "retry":
                allow_model = body.get("ai")
                if "ai" in body and type(allow_model) is not bool:
                    raise ValueError("请明确选择是否启用 AI 分析")
                old = self.get(body["id"])
                body = self.get(old["id"], True)
                if old.get("status") == "running":
                    raise ValueError("任务仍在运行。")
                if old.get("ai") is False or allow_model is False:
                    body["ai"] = False
            if body.get("parent"):
                parent = self.get(body["parent"])
                if body.get("choice") and not any(
                    x["id"] == body["choice"] for x in parent.get("choices", [])
                ):
                    raise ValueError("请选择当前候选列表中的对象")
            elif body.get("choice"):
                raise ValueError("请先选择上轮查询")
            validate(body)
            if body.get("source") == "previous" and parent.get("status") != "completed":
                raise ValueError("上轮研究没有完整结果，请先重试或改用本地论文库。")
            rid = new_id()
            state = dict(
                id=rid,
                question=body["question"],
                parent=body.get("parent"),
                status="running",
                started=time.time(),
                mode=body.get("mode", "auto"),
                progress=[],
                error="",
                warnings=[],
                plan={},
                choices=[],
                stats=dict(tokens=0, current=0, baseline=0, pending=0, analyzed=0),
            )
            if old and old["status"] in ("cancelled", "failed"):
                state["resume"] = old.get("resume") or old["id"]
            with self.db() as c:
                c.execute(
                    "INSERT INTO runs VALUES (?,?,?,?)",
                    (rid, state["started"], encoded(body), encoded(state)),
                )
            self.active = rid
            self.finishing = False
            self.stop.clear()
            try:
                threading.Thread(target=self.execute, args=(state, body), daemon=True).start()
            except (RuntimeError, OSError):
                self.active = None
                state.update(status="failed", finished=time.time(), error="任务线程启动失败，请稍后重试。")
                self.save(state)
                raise RuntimeError(state["error"]) from None
            return {"id": rid}

    def execute(self, s, body):
        start_clock = time.monotonic()
        stages = s["stats"]["stages"] = []

        def stage(name):
            elapsed = round(1000 * (time.monotonic() - start_clock))
            if stages:
                stages[-1]["ms"] = elapsed - stages[-1]["startMs"]
            if name:
                stages.append({"name": name, "startMs": elapsed})
            s["stats"]["durationMs"] = elapsed

        def progress(text):
            if self.stop.is_set():
                raise InterruptedError()
            s["progress"] = (s["progress"] + [text])[-80:]
            self.save(s)

        def warn(text):
            if text not in s["warnings"]:
                s["warnings"].append(text)

        try:
            stage("任务规划")
            progress("调度 Agent · 解析问题和上下文")
            parent = self.get(s["parent"]) if s.get("parent") else {}
            ask = None
            if body.get("ai", True) and (not body.get("choice") or parent.get("ai", True)):
                try:
                    ask = ModelSession(s["stats"], progress)
                except (ValueError, OSError, RuntimeError):
                    warn("无法加载 DeepSeek，使用本地提取。")
            s["ai"] = bool(ask)
            plan = None
            if body.get("choice"):
                chosen = next(x for x in parent["choices"] if x["id"] == body["choice"])
                plan = dict(parent["plan"], entity=chosen["name"], kind=chosen["kind"], oid=chosen["id"])
            elif s.get("resume"):
                plan = self.get(s["resume"])["plan"]
            if not plan:
                plan = plan_request(body, parent, ask, warn)
            s.update(plan=plan, mode=plan["mode"])
            stage("检索与核验")
            entity = plan["entity"]
            if entity:
                prior = parent.get("plan", {})
                if (
                    prior.get("oid")
                    and prior.get("kind") == plan["kind"]
                    and norm(prior.get("entity")) == norm(entity)
                ):
                    plan["oid"] = prior["oid"]
                if match_site(entity):
                    plan["kind"] = "lab"
                progress("身份核验 · 核对公开标识与论文署名")
                matches = self.network.resolve(entity)
                aliases = [
                    a
                    for r in matches
                    if r["kind"] == plan["kind"]
                    for a in [r["name"], *r.get("aliases", [])]
                ]
                if body.get("choice"):
                    aliases.append(parent["plan"]["entity"])
                plan["aliases"] = aliases[:10]
                if plan["source"] == "auto" and not plan.get("oid") and plan["kind"] != "lab":
                    try:
                        choices = identity_choices(entity, plan["kind"], self.network)
                    except RuntimeError as e:
                        warn(str(e))
                        choices = []
                    if len(choices) > 1 or (choices and norm(choices[0]["name"]) != norm(entity)):
                        s.update(status="clarify", choices=choices)
                        return
                    if choices:
                        plan["oid"] = choices[0]["id"]
                if not plan.get("oid") and plan["kind"] == "author":
                    warn("未取得唯一作者标识。同名论文需在论文证据中核验后才能纳入画像。")
            progress(f"检索 Agent · {plan['topic']} · {plan['start'] or '不限年份'} 至 {plan['end']}")
            saved = set(self.saved())
            local = self.library()
            if plan["source"] == "previous":
                local = [
                    p
                    for p in parent.get("papers", [])
                    if p["window"] == "current"
                    or (p["window"] == "baseline" and p["id"] in plan.get("ids", []))
                ]
            if plan["source"] == "saved":
                local = [p for p in local if p["id"] in saved]
            if plan["source"] == "followed":
                names = {norm(n) for x in self.network.follows() for n in [x["name"], *x.get("aliases", [])]}
                local = [
                    p
                    for p in local
                    if any(norm(n) in names for n in p["authors"] + p.get("affiliations", []))
                ]
                warn("已关注筛选按本地署名或机构匹配，仅用于发现论文，不证明作者身份。")
            reader = Retriever(self.root / (s.get("resume") or s["id"]) / "pages", progress, warn)
            private_plan = dict(plan)
            if entity:
                with self.db() as c:
                    private_plan["confirmed"] = dict(
                        c.execute("SELECT pid,evidence FROM decisions WHERE subject=?", (subject_key(plan),))
                    )
            if entity and plan["kind"] != "author":
                private_plan["members"] = [
                    norm(r["name"])
                    for n in {entity, *plan.get("aliases", [])[:3]}
                    for r in self.network.members(n)
                ]
            site = match_site(entity)
            if site and plan["source"] == "auto":
                progress("实验室核验 · 从公开成果列表查找论文链接")
                refs = public_ids(site, self.root / "feeds", warn)
                extra = read_list(reader, refs, plan["limit"], local, warn)
                local = extra + [p for p in local if p["id"] not in refs]
                warn("实验室成果页为公开选集，不能代表全部历史论文。")
            papers = reader.collect(private_plan, local)
            s["metrics"] = reader.metrics
            for window in ("current", "baseline", "pending"):
                s["stats"][window] = sum(p["window"] == window for p in papers)
            progress(f"检索完成 · 当期 {s['stats']['current']} 篇，待核实 {s['stats']['pending']} 篇")
            if not papers and any("暂时不可用" in x or "请求失败" in x for x in s["warnings"]):
                raise RuntimeError("未能取得有效数据，请重试。可改用本地论文库。")
            if papers:
                progress("信号源发现 · 更新论文库、署名与合作关系")
                try:
                    s["discovery"] = self.add(papers)
                except (ValueError, sqlite3.Error, RuntimeError) as e:
                    warn(f"信号源更新未完成（{type(e).__name__}），可在信号源中心重新扫描。")
            stage("选读与评审")
            result = analyze(
                plan, [p for p in papers if p["window"] != "pending"], ask, progress, self.root / "cards"
            )
            stage("整理与保存")
            s["stats"]["analyzed"] = sum(c["ai"] for c in result["cards"])
            s["stats"]["selected"] = sum(bool(r["selected"]) for r in result["ranking"])
            s["stats"]["quality"] = result.get("coverage", {})
            if s["stats"]["analyzed"]:
                reviewed = {r["id"] for r in result["ranking"] if r.get("ai")}
                try:
                    self.add([p for p in papers if p["id"] in reviewed], result["ranking"])
                except sqlite3.Error:
                    warn("信号源评分暂时未更新，论文评审仍可在报告内查看。")
            if s["stats"]["pending"]:
                warn(f"另有 {s['stats']['pending']} 篇归属待核实，仅列入清单，不用于研究画像。")
                if not s["stats"]["current"]:
                    result["markdown"] = (
                        "## 暂无已核实的成果\n\n请打开「论文」页签，选择「待核实」，按原文核对署名。确认归属后点击重试即可生成研究画像。"
                    )
            if s["warnings"]:
                result["markdown"] += "\n\n## 数据范围与限制\n\n" + "\n".join("- " + m for m in s["warnings"])
            if reader.metrics:
                result["markdown"] += "\n\n检索覆盖（扫描 / 接口命中）　" + " · ".join(
                    f"{x['source']} {x['scanned']} / {x['total']}" for x in reader.metrics
                )
            for m in result.get("warnings", []):
                warn(m)
            progress("正在保存本地报告和证据清单")
            write_json(self.root / s["id"] / "report.json", dict(result=result, papers=papers))
            with self.lock:
                if self.stop.is_set():
                    raise InterruptedError()
                self.finishing = True
                s["progress"].append("已保存本地报告和证据清单")
                s["status"] = "completed"
        except InterruptedError:
            s.update(status="cancelled", error="已停止，已完成的查询页和阅读卡片保留在本地。")
        except Exception as exc:
            s.update(
                status="failed",
                error=str(exc)[:300]
                if isinstance(exc, (ValueError, RuntimeError))
                else f"当前步骤未完成（{type(exc).__name__}），请检查数据或服务后重试。",
            )
            import traceback

            try:
                write_json(
                    self.root / s["id"] / "failure.json",
                    {"type": type(exc).__name__, "frames": traceback.format_tb(exc.__traceback__)},
                )
            except OSError:
                warn("本机无法写入诊断日志，请检查磁盘空间与目录权限。")
        finally:
            with self.lock:
                stage(None)
                s["finished"] = time.time()
                self.active = None
                try:
                    self.save(s)
                except (sqlite3.Error, OSError):
                    # Retry the terminal write on read or before accepting another task.
                    self.unsaved = s

    def monitor(self, body=None):
        with self.lock, self.db() as c:
            row = c.execute("SELECT v FROM config WHERE k='monitor'").fetchone()
            config = (
                json.loads(row[0])
                if row
                else dict(enabled=False, days=1, topic="机器学习", last="", note="未开启", stamp=0)
            )
            if body is not None:
                if type(body.get("enabled")) != bool or body.get("days") not in (1, 7):
                    raise ValueError("请选择每天或每周")
                topic = str(body.get("topic", "")).strip()[:80]
                config.update(
                    enabled=body["enabled"],
                    days=body["days"],
                    topic=topic or "机器学习",
                    stamp=0,
                    note="等待下一次检查" if body["enabled"] else "已暂停",
                )
                c.execute("INSERT OR REPLACE INTO config VALUES ('monitor',?)", (encoded(config),))
            return config

    def tick(self):
        config = self.monitor()
        now = time.time()
        if not config["enabled"] or self.active or now - config["stamp"] < config["days"] * 86400:
            return
        logs = []
        try:
            gap = (now - config.get("success", now)) // 86400
            lookback = max(config["days"], int(gap)) + 1
            plan = plan_request(
                dict(question=config["topic"], days=min(lookback, 36500), mode="digest", limit=0),
                {},
                None,
                logs.append,
            )
            if (
                not plan["terms"]
                and plan["categories"] == ["cs.AI", "cs.LG", "cs.CL"]
                and re.search("[A-Za-z]{3}", config["topic"])
            ):
                plan.update(terms=[config["topic"]], categories=[])

            def check(_):
                if self.monitor() != config:
                    raise InterruptedError("任务已暂停或配置已变更")

            reader = Retriever(self.root / "sync" / str(int(now)), check, logs.append)
            found = {p["id"]: p for p in reader.collect(plan, [])}
            check("")
            if not logs:
                try:
                    for p in reader.changed(plan):
                        found[p["id"]] = p
                except (ValueError, OSError):
                    logs.append("修订记录未同步完成")
            check("")
            outcome = self.add(list(found.values()))
            logs.insert(0, f"扫描 {len(found)} 篇 · " + outcome["message"])
        except Exception as e:
            logs.append(f"同步遇到 {type(e).__name__}，将在稍后重试")
        with self.lock, self.db() as c:
            if self.monitor() != config:
                return
            if len(logs) == 1 and logs[0].startswith("扫描"):
                config["success"] = now
            config.update(
                stamp=now if config.get("success") == now else now - config["days"] * 86400 + 3600,
                last=datetime.now(CN).strftime("%Y-%m-%d %H:%M"),
                note=" ".join(logs)[:350],
            )
            c.execute("INSERT OR REPLACE INTO config VALUES ('monitor',?)", (encoded(config),))

    def maintain(self):
        while True:
            try:
                self.tick()
            except (sqlite3.Error, OSError, ValueError):
                pass
            time.sleep(60)


def subject_key(plan):
    return plan["kind"] + ":" + str(plan.get("oid") or norm(plan["entity"]))
