"""Local React dashboard, evidence review and research task endpoints."""

import argparse
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.request
import webbrowser
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from dotenv import load_dotenv

from .collection import config_for, report, start_collection
from .engine import approve, diagnose, proposal_for, reject, reverify, rollback
from .qa import GroundedQA
from .retrieval import PID
from .storage import ROOT, RUNS, load_run, new_id, write_json
from .workbench import Workbench, export

DIST = ROOT / "web" / "dist"
BOOKMARKS = ROOT / ".local" / "bookmarks.json"
LOCK = threading.Lock()
JOB = {}
TOKEN = secrets.token_urlsafe()
ID = r"\d{8}-\d{6}-[a-f0-9]{6}"
PAPER = r"\d{4}\.\d{4,5}"
PORT = 8765


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def task(rid):
    if not re.fullmatch(ID, rid):
        raise ValueError("无效记录")
    folder, s = load_run(rid)
    if s.get("mode") != "collection" or s.get("id") != rid:
        raise ValueError("该任务不属于论文采集记录")
    return folder, s


def output_dir(folder, s):
    out = s["collection"]["output"]
    if not re.fullmatch("output|rerun-" + ID, out) or (folder / out).resolve().parent != folder.resolve():
        raise ValueError("无效结果目录")
    return folder / out


def summary(s):
    d = s["collection"]
    return {
        **{k: d.get(k) for k in ("label", "count", "kind", "legacy", "config", "exit_code")},
        "id": s["id"],
        "status": s["status"],
        "started": s["started_at"],
        "updated": s["updated_at"],
        "ai": s.get("ai_enabled", True),
        "canResume": bool(s["messages"]),
        "canRollback": bool(s["approvals"]) and s["status"] != "rolled_back",
    }


def history():
    rows = []
    for file in sorted(RUNS.glob("*/state.json"), reverse=True):
        try:
            _, s = task(file.parent.name)
            rows.append(summary(s))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return rows


def papers(folder, s):
    items = read_json(output_dir(folder, s) / "papers.json", [])
    rows = []
    if not isinstance(items, list):
        return rows
    for item in items:
        if not isinstance(item, dict):
            continue
        if s["collection"]["legacy"]:
            item = dict(
                id=item.get("ID"),
                title=item.get("Title"),
                abstract=item.get("Abstract"),
                published=item.get("Published_Date"),
                authors=str(item.get("Authors", "")).split(", "),
                categories=str(item.get("All_Categories", "")).split(", "),
                source="信号源作者",
            )
        pid = re.sub(r"v\d+$", "", str(item.get("id", "")))
        if not re.fullmatch(PAPER, pid):
            continue
        paper = {"id": pid}
        for k in ("title", "abstract", "published", "source"):
            paper[k] = str(item.get(k) or "")
        for k in ("authors", "categories"):
            paper[k] = [x for x in item[k] if isinstance(x, str)] if isinstance(item.get(k), list) else []
        rows.append(paper)
    return rows


def legacy_library():
    unique = {}
    for row in history():
        if row["kind"] not in ("ok", "legacy", "fallback"):
            continue
        for p in papers(*task(row["id"])):
            p["url"] = "https://arxiv.org/abs/" + p["id"]
            p["updated"] = ""
            unique.setdefault(p["id"], p)
    return list(unique.values())


@lru_cache(maxsize=1)
def studio():
    app = Workbench(ROOT / ".local" / "research", legacy_library, lambda: read_json(BOOKMARKS, []))
    app.knowledge = GroundedQA(app)
    app.after_add = app.knowledge.background_refresh
    return app


def details(rid):
    folder, s = task(rid)
    d = s["collection"]
    result = {
        **summary(s),
        "issues": d["issues"],
        "advice": d.get("advice"),
        "error": s.get("error"),
        "diagnosis": s.get("last_message") if s["status"] == "diagnosed_no_patch" else None,
        "tests": s.get("last_test"),
        "model": s.get("model"),
        "steps": s.get("steps", 0),
    }
    log = folder / "workspace" / "run.log"
    result["log"] = log.read_text(encoding="utf-8", errors="replace")[-15000:] if log.exists() else ""
    out = output_dir(folder, s)
    result["metrics"] = read_json(out / "metrics.json", {})
    result["files"] = [k for k in ("csv", "json", "md") if download_path(folder, s, k)]
    if s["status"] == "awaiting_approval":
        prop = proposal_for(folder, s)
        result["proposal"] = {k: prop[k] for k in ("id", "diagnosis", "diff")}
    return result


def download_path(folder, s, ext):
    out = output_dir(folder, s)
    if ext == "md":
        path = folder / "report.md"
    elif ext == "json":
        path = out / "papers.json"
    elif ext == "csv":
        path = (
            next(out.glob("latest_arxiv_papers_*.csv"), None)
            if s["collection"]["legacy"]
            else out / "papers.csv"
        )
    else:
        raise ValueError("未知格式")
    if path and path.is_file() and path.resolve().is_relative_to(folder.resolve()):
        return path


def execute(rid, action, data):
    error = None
    try:
        if action == "start":
            start_collection(data["cfg"], legacy=data["legacy"], ai=data["ai"], run_id=rid)
        else:
            if action == "approve":
                approve(rid, data["proposal"])
            elif action == "reject":
                reject(rid, data.get("feedback") or "用户拒绝本方案，请重新排查。")
            elif action == "rollback":
                rollback(rid)
            elif action == "resume":
                diagnose(rid)
            elif action == "verify":
                reverify(rid)
            folder, s = task(rid)
            report(folder, s)
    except Exception as exc:
        error = (
            str(exc)[:350]
            if isinstance(exc, (ValueError, RuntimeError))
            else f"操作未完成，{type(exc).__name__}。请检查本地环境。"
        )
    finally:
        with LOCK:
            JOB.update(running=False, error=error, finished=time.time())
        if action in ("start", "verify", "approve"):
            studio().knowledge.background_refresh()


def command(action, data):
    with LOCK:
        if action == "bookmark":
            pid = data.get("id", "")
            if (
                not isinstance(pid, str)
                or not re.fullmatch(PID, pid)
                or type(data.get("saved")) is not bool
            ):
                raise ValueError("无效论文编号")
            ids = set(read_json(BOOKMARKS, []))
            (ids.add if data["saved"] else ids.discard)(pid)
            write_json(BOOKMARKS, sorted(ids))
            if (
                BOOKMARKS == ROOT / ".local" / "bookmarks.json"
                and (ROOT / ".local" / "research" / "network.db").exists()
            ):
                studio().network.bookmark(pid, data["saved"])
            return {"saved": sorted(ids)}
        if JOB.get("running"):
            raise ValueError("已有任务在执行，请等待完成")
        if action == "start":
            days, limit = data.get("days", 7), data.get("limit", 50)
            if type(days) is not int or type(limit) is not int:
                raise ValueError("请填写整数天数和篇数")
            legacy = data.get("legacy") is True
            data = {
                "cfg": config_for(7, 50) if legacy else config_for(days, limit),
                "legacy": legacy,
                "ai": data.get("ai", True) is True,
            }
            rid = new_id()
        else:
            rid = data.get("id", "")
            _, s = task(rid)
            status = s["status"]
            if action in ("approve", "reject"):
                if status != "awaiting_approval" or data.get("proposal") != s.get("proposal_id"):
                    raise ValueError("修复方案已变化，请刷新后重新审阅")
            elif action == "rollback":
                if not s["approvals"] or status in ("rolled_back", "awaiting_approval", "applying"):
                    raise ValueError("当前无法回退")
            elif action == "resume":
                if not s["messages"] or status in (
                    "awaiting_approval",
                    "verified",
                    "rolled_back",
                    "applying",
                ):
                    raise ValueError("当前无法继续诊断")
            elif action != "verify" or status not in ("applying", "verification_failed"):
                raise ValueError("不支持此操作")
        JOB.clear()
        JOB.update(id=rid, action=action, running=True, started=time.time())
        threading.Thread(target=execute, args=(rid, action, data), daemon=False).start()
        return dict(JOB)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, data, status=200, mime="application/json; charset=utf-8", filename=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        )
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self, post=False):
        host = f"127.0.0.1:{self.server.server_port}"
        if (
            self.headers.get("Host") != host
            or self.headers.get("Origin", "http://" + host) != "http://" + host
        ):
            return self.send({"error": "仅允许本机访问"}, 403)
        path = urlsplit(self.path).path
        if post:
            if self.headers.get("X-Paper-Token") != TOKEN or not path.startswith("/api/"):
                return self.send({"error": "页面会话已更新，请刷新"}, 403)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (4_000_000 if path == "/api/network" else 16384):
                raise ValueError("请求大小异常")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("无效请求")
            if path in ("/api/research", "/api/research/retry", "/api/research/cancel"):
                return self.send(studio().command(path.split("/")[-1], payload))
            if path == "/api/knowledge":
                return self.send(studio().knowledge.query(payload))
            if path == "/api/network":
                return self.send(studio().network_action(payload))
            if path == "/api/monitor":
                return self.send(studio().monitor(payload))
            return self.send(command(path[5:], payload))
        if path == "/api/health":
            return self.send({"service": "paper-triage-react", "studio": 1, "researchTelemetry": True})
        if path == "/api/knowledge":
            return self.send(studio().knowledge.refresh())
        if path == "/api/research":
            return self.send(studio().listing())
        if path == "/api/network":
            params = parse_qs(urlsplit(self.path).query)
            return self.send(
                studio().network.overview(
                    **{k: v[0] for k, v in params.items() if k in ("q", "status", "kind", "page")}
                )
            )
        if path == "/api/monitor":
            return self.send(studio().monitor())
        match = re.fullmatch("/api/research/(" + ID + ")(/md|/csv|/json)?", path)
        if match:
            rid, ext = match.groups()
            record = studio().get(rid)
            if not ext:
                return self.send(record)
            if record["status"] != "completed":
                raise ValueError("任务还没有生成报告")
            return self.send(
                export(record, ext[1:]), 200, "application/octet-stream", f"PaperPilot-{rid}.{ext[1:]}"
            )
        if path == "/api/state":
            with LOCK:
                job = dict(JOB)
            return self.send(
                {
                    "runs": history(),
                    "job": job,
                    "token": TOKEN,
                    "saved": read_json(BOOKMARKS, []),
                    "model": os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
                }
            )
        if path == "/api/library":
            return self.send(studio().library())
        match = re.fullmatch("/api/run/(" + ID + ")(/papers|/csv|/json|/md)?", path)
        if match:
            rid, ext = match.groups()
            if not ext:
                return self.send(details(rid))
            folder, s = task(rid)
            if ext == "/papers":
                return self.send(papers(folder, s))
            file = download_path(folder, s, ext[1:])
            if file:
                return self.send(
                    file.read_bytes(), 200, "application/octet-stream", f"papers-{rid}.{ext[1:]}"
                )
        file = DIST / ("index.html" if path == "/" else path[1:])
        if file.resolve().is_relative_to(DIST.resolve()) and file.is_file():
            mime = "application/javascript" if file.suffix == ".js" else mimetypes.guess_type(str(file))[0]
            return self.send(file.read_bytes(), 200, mime or "application/octet-stream")
        self.send({"error": "未找到记录或文件"}, 404)

    def do_GET(self):
        self.safe(False)

    def do_POST(self):
        self.safe(True)

    def safe(self, post):
        try:
            self.handle_request(post)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (ValueError, TypeError, KeyError, OSError, RuntimeError, sqlite3.Error) as exc:
            self.send(
                {
                    "error": str(exc)[:160]
                    if type(exc) in (ValueError, RuntimeError)
                    else "未找到可读取的任务数据，请检查本地存储或网络"
                },
                400,
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", override=False)
    url = f"http://127.0.0.1:{PORT}/"
    if not (DIST / "index.html").exists():
        raise RuntimeError("缺少前端构建文件，请在 web 下运行 npm ci 和 npm run build")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        with urllib.request.urlopen(url + "api/health", timeout=3) as r:
            if json.load(r).get("service") != "paper-triage-react":
                raise RuntimeError("本地端口被其他应用占用")
        if args.open:
            webbrowser.open(url)
        return
    if args.open:
        webbrowser.open(url)
    app = studio()
    threading.Thread(target=app.knowledge.background_refresh, daemon=True).start()
    threading.Thread(target=app.maintain, daemon=True).start()
    print(url, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
