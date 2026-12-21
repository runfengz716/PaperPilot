import argparse
import json
import os
import subprocess
import sys

from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from .collection import config_for, report, start_collection
from .engine import approve, create_run, diagnose, proposal_for, reject, reverify, rollback
from .fixtures import CASES
from .model import key_from_environment
from .storage import ROOT, RUNS, load_run

console = Console()
LABELS = {
    "collected": "采集完成",
    "collecting": "正在采集",
    "needs_review": "请查看采集检查结果",
    "created": "已创建",
    "diagnosing": "诊断中",
    "awaiting_approval": "等待确认（尚未修改）",
    "verified": "固定验收通过",
    "verification_failed": "验收失败",
    "error": "执行错误",
    "interrupted": "已中断",
    "rejected": "已拒绝方案",
    "rolled_back": "已回退",
    "step_limit": "达到步数上限",
    "budget_exceeded": "达到预算上限",
    "diagnosed_no_patch": "诊断结束，未提交修复",
    "applying": "审批应用过程中断待复核",
}


def show(state, diff=True):
    if state["mode"] == "collection":
        data = state["collection"]
        folder = RUNS / state["id"]
        console.print(
            Panel(
                f"{data['label']}  ·  {data['count']} 篇\n任务 {state['id']}  ·  {LABELS.get(state['status'], state['status'])}",
                title="论文采集助手",
            )
        )
        for issue in data["issues"]:
            console.print("• " + issue, markup=False, style="yellow")
        console.print(data.get("advice", ""), markup=False)
        if state["status"] == "diagnosed_no_patch":
            console.print(state.get("last_message", ""), markup=False)
        if state.get("error"):
            console.print(state["error"], markup=False, style="red")
        out = folder / data["output"]
        files = [
            f.name
            for f in sorted(out.iterdir())
            if f.suffix == ".csv" or f.name in ("papers.json", "papers.html")
        ]
        if files:
            console.print("结果文件  " + "  ·  ".join(files), markup=False)
        console.print("任务目录  " + str(folder), markup=False)
        if state.get("last_test"):
            test = state["last_test"]
            console.print(f"隔离检查通过 {test.get('passed_count', 0)}/6", test.get("error", ""))
            for r in test.get("tests", []):
                if not r["passed"]:
                    console.print(r, markup=False)
        if state["status"] == "awaiting_approval":
            plan = proposal_for(folder, state)
            console.print(plan["diagnosis"], markup=False)
            console.print(Syntax(plan["diff"], "diff", word_wrap=True))
            console.print("方案编号 " + plan["id"])
        return
    console.print(
        Panel(
            f"任务 [bold]{state['id']}[/bold]\n案例 {state['case']} · 模式 {state['mode']}\n"
            f"状态：{LABELS.get(state['status'], state['status'])}\n模型调用 {state['steps']} 次 · "
            f"累计 tokens {state['usage'].get('total_tokens', 0)}",
            title="Paper Triage Agent",
        )
    )
    if state["mode"] == "offline":
        console.print("[yellow]离线固定脚本演示，不代表 AI 自主诊断效果。[/yellow]")
    if state.get("error"):
        console.print(state["error"], markup=False)
    if state.get("last_test"):
        t = state["last_test"]
        console.print(
            f"固定验收：{t.get('passed_count', 0)}/{t.get('total', 8)}；通过={t.get('passed', False)}"
        )
        for row in t.get("tests", []):
            if not row["passed"]:
                console.print(f"  × {row['name']}: {row.get('error', '')}", markup=False)
        if t.get("infrastructure_error"):
            console.print(t.get("error", ""), markup=False)
    if state["status"] == "awaiting_approval":
        folder, _ = load_run(state["id"])
        p = proposal_for(folder, state)
        console.print(p["diagnosis"], markup=False)
        if diff:
            console.print(Syntax(p["diff"], "diff", word_wrap=True))
        console.print(f"方案编号：{p['id']}")
        console.print(f"确认：paper-triage approve {state['id']} --proposal {p['id']}")
        console.print(f"拒绝：paper-triage reject {state['id']}")
    console.print(f"记录：{RUNS / state['id']}")


def main():
    load_dotenv(ROOT / ".env", override=False)
    parser = argparse.ArgumentParser(description="论文采集流水线故障排查 Agent")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="检查环境，不展示密钥")
    sub.add_parser("cases", help="列出内置合成案例")
    p = sub.add_parser("collect", help="真实采集并检查结果")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--signals", action="store_true", help="运行原信号源作者脚本")
    p.add_argument("--no-ai", action="store_true", help="只做本地检查")
    sub.add_parser("menu", help="交互式启动器")
    p = sub.add_parser("start", help="创建新样例副本并诊断，始终停在审批前")
    p.add_argument("--case", choices=list(CASES), default="pagination")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--max-steps", type=int, default=12)
    for name in ["resume", "status", "reject", "rollback", "verify", "report"]:
        p = sub.add_parser(name)
        p.add_argument("run_id")
        if name == "reject":
            p.add_argument("--feedback", default="用户拒绝该方案，请调整后重新提出修改。")
    p = sub.add_parser("approve")
    p.add_argument("run_id")
    p.add_argument("--proposal", required=True)
    args = parser.parse_args()
    try:
        if args.command == "menu":
            menu()
        elif args.command == "collect":
            state = start_collection(
                config_for(args.days, args.limit), legacy=args.signals, ai=not args.no_ai
            )
            show(state)
            if state["collection"]["kind"] not in ("ok", "legacy", "empty", "fallback"):
                raise SystemExit(1)
        elif args.command == "doctor":
            console.print("Python " + sys.version.split()[0])
            console.print("项目 " + str(ROOT))
            r = subprocess.run(
                ["docker", "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            console.print(
                "Docker " + (r.stdout.strip() if r.returncode == 0 else "未就绪，请启动 Docker Desktop")
            )
            try:
                key_from_environment()
                console.print("DeepSeek 密钥：已配置（不显示）")
            except Exception:
                console.print("DeepSeek 密钥：未就绪，请检查 .env")
        elif args.command == "cases":
            table = Table("案例", "现象")
            for name, description in CASES.items():
                table.add_row(name, description)
            console.print(table)
        elif args.command == "start":
            id = create_run(args.case, "offline" if args.offline else "live")
            console.print(f"已创建任务 {id}，正在读取证据与运行验收……")
            state = diagnose(id, max_steps=args.max_steps)
            show(state)
        elif args.command == "resume":
            show(diagnose(args.run_id))
        elif args.command == "approve":
            show(approve(args.run_id, args.proposal))
        elif args.command == "reject":
            show(reject(args.run_id, args.feedback))
        elif args.command == "rollback":
            show(rollback(args.run_id))
        elif args.command == "verify":
            show(reverify(args.run_id))
        elif args.command == "status":
            show(load_run(args.run_id)[1])
        elif args.command == "report":
            folder, state = load_run(args.run_id)
            if state["mode"] == "collection":
                report(folder, state)
                show(state)
                return
            content = f"# 排查记录 {args.run_id}\n\n案例：{state['case']}\n\n模式：{state['mode']}；模型：{state.get('model')}\n\n状态：{LABELS.get(state['status'], state['status'])}\n\n"
            content += (
                "## 实测数据\n\n"
                + f"模型调用 {state['steps']} 次，tokens {state['usage'].get('total_tokens', 0)}；批准 {len(state['approvals'])} 次。\n\n"
            )
            if state.get("proposal_id"):
                proposal = proposal_for(folder, state)
                content += (
                    "## 诊断与修改\n\n"
                    + proposal["diagnosis"]
                    + "\n\n```diff\n"
                    + proposal["diff"]
                    + "\n```\n"
                )
            content += (
                "\n## 固定验收\n\n```json\n"
                + json.dumps(state.get("last_test"), ensure_ascii=False, indent=2)
                + "\n```\n"
            )
            content += "\n合成样例实验，不代表生产效果。offline 为预置正确答案演示，不计为 AI 成绩。\n"
            (folder / "report.md").write_text(content, encoding="utf-8")
            console.print(Markdown(content))
            console.print(str(folder / "report.md"))
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        console.print(str(exc), markup=False, style="red")
        raise SystemExit(1)


def review(state):
    while True:
        show(state)
        rid = state["id"]
        folder = RUNS / rid
        if state["status"] == "awaiting_approval":
            console.print("确认后，将在隔离环境测试补丁，联网重跑成功后启用。")
            action = input("1 确认修复并重跑   2 拒绝方案   回车返回 > ").strip()
            if action == "1":
                state = approve(rid, state["proposal_id"])
            elif action == "2":
                state = reject(rid)
            else:
                return
        else:
            actions = {"1": "打开结果目录", "2": "打开检查报告", "3": "重新采集"}
            if (folder / state["collection"]["output"] / "papers.html").is_file():
                actions["7"] = "浏览论文与摘要"
            if state.get("messages") and state["status"] not in ("verified", "rolled_back", "applying"):
                actions["4"] = "继续诊断"
            if state.get("approvals") and state["status"] != "rolled_back":
                actions["5"] = "回退修改"
            if state["status"] in ("applying", "verification_failed"):
                actions["6"] = "重新验收补丁"
            action = input("   ".join(k + " " + v for k, v in actions.items()) + "   回车返回 > ").strip()
            if action not in actions:
                return
            if action == "7":
                os.startfile(str(folder / state["collection"]["output"] / "papers.html"))
                return
            if action in ("1", "2"):
                os.startfile(
                    str(folder / state["collection"]["output"] if action == "1" else folder / "report.md")
                )
                return
            if action == "3":
                cfg = state["collection"]["config"]
                from datetime import date

                days = (date.fromisoformat(cfg["end_date"]) - date.fromisoformat(cfg["start_date"])).days + 1
                state = start_collection(
                    config_for(days, cfg["max_results"]), legacy=state["collection"]["legacy"]
                )
            if action == "4":
                state = diagnose(rid)
            if action == "5":
                state = rollback(rid)
            if action == "6":
                state = reverify(rid)
        report(RUNS / state["id"], state)


def menu():
    while True:
        console.print("\n[bold cyan]论文采集助手[/bold cyan]   arXiv · 最近 7 天 · 最多 50 篇 · 不限作者")
        console.print(
            "1  开始收集论文\n2  查看历史与修复方案\n3  自定义天数和篇数\n4  运行原信号源作者脚本\n5  故障演示与旧任务\n0  退出"
        )
        try:
            choice = input("选择（回车开始收集）> ").strip()
            if choice == "0":
                return
            if choice in ("", "1", "4"):
                review(start_collection(config_for(), legacy=choice == "4"))
            elif choice == "3":
                days = int(input("最近几天（1–31，默认 7）> ") or 7)
                limit = int(input("最多几篇（1–500，默认 50）> ") or 50)
                review(start_collection(config_for(days, limit)))
            elif choice == "2":
                history = []
                for p in sorted(RUNS.glob("*/state.json"), reverse=True):
                    try:
                        s = load_run(p.parent.name)[1]
                    except (OSError, ValueError):
                        continue
                    if s.get("mode") == "collection":
                        history.append(s)
                        console.print(
                            f"{len(history)}  {s['id']}  {s['collection']['label']}  {s['collection']['count']} 篇  {LABELS.get(s['status'], s['status'])}"
                        )
                    if len(history) == 20:
                        break
                if history:
                    n = int(input("选择记录序号（回车返回）> ") or 0)
                    if 1 <= n <= len(history):
                        review(history[n - 1])
                else:
                    console.print("尚无采集记录。")
            elif choice == "5":
                old = input("输入旧任务编号，或回车创建离线演示 > ").strip()
                if not old:
                    old = create_run("mixed", "offline")
                    diagnose(old)
                state = load_run(old)[1]
                if state["mode"] == "collection":
                    review(state)
                    continue
                show(state)
                action = input("输入 approve / reject / resume / rollback，或回车返回 > ").strip()
                if action == "approve" and state["status"] == "awaiting_approval":
                    show(approve(old, state["proposal_id"]))
                elif action in ("reject", "resume", "rollback"):
                    show({"reject": reject, "resume": diagnose, "rollback": rollback}[action](old))
        except (ValueError, OSError, RuntimeError) as exc:
            console.print(str(exc), style="red", markup=False)
        except (KeyboardInterrupt, EOFError):
            return


if __name__ == "__main__":
    main()
