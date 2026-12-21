"""Optional local compatibility mode for the user's original signal-author script."""

import csv
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from .collection import LEGACY, worker


def run_original(folder, output, cfg):
    base = Path(os.getenv("PAPER_SIGNAL_DIR") or LEGACY)
    python = Path(os.getenv("PAPER_SIGNAL_PYTHON") or sys.executable)
    script = base / "get_arxiv_latest_v1114.py"
    signal = base / "信号源信息.csv"
    log = folder / "workspace" / "run.log"
    if not all(p.is_file() for p in (python, script, signal)):
        return 127, "environment", ["请检查原脚本、信号源信息.csv 和 Python 解释器路径"], 0
    with signal.open(encoding="utf-8-sig", newline="") as f:
        if not any((r.get("name") or "").strip() for r in csv.DictReader(f)):
            return 1, "environment", ["信号源缺少有效 name 列"], 0
    local = output / signal.name
    days = (date.fromisoformat(cfg["end_date"]) - date.fromisoformat(cfg["start_date"])).days
    print("运行原信号源脚本，使用原分类、作者名单与匹配规则，可能需要较长时间。", flush=True)
    try:
        shutil.copyfile(signal, local)
        code = worker(
            [str(python), "-X", "utf8", "-u", str(script), "--days", str(max(1, days))], output, log, 3600
        )
    finally:
        local.unlink(missing_ok=True)
    text = log.read_text(encoding="utf-8", errors="replace")
    files = list(output.glob("latest_arxiv_papers_*.csv"))
    issues = []
    rows = []
    if len(files) == 1:
        with files[0].open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not {"ID", "Title", "Abstract_URL", "Published_Date", "Matched_Authors"}.issubset(
                reader.fieldnames or []
            ):
                issues.append("原脚本 CSV 列不完整")
            rows = list(reader)
        if any(not r.get("Title") or not r.get("ID") or not r.get("Matched_Authors") for r in rows):
            issues.append("原脚本有空字段")
        if len(set(re.sub(r"v\d+$", "", r.get("ID") or "") for r in rows)) != len(rows):
            issues.append("原脚本存在重复论文")
        if not issues:
            from .storage import write_json

            write_json(output / "papers.json", rows)
    if code == 124:
        return code, "timeout", ["原脚本运行超过一小时"], len(rows)
    if re.search("连通性失败|连接测试失败|无法连接|查询出错|HTTP Error|TimeoutError", text):
        return code, "network", ["原脚本报告网络或分类查询失败，请核对本地日志"], len(rows)
    if code or "Traceback" in text:
        return (
            code,
            "environment" if "ModuleNotFoundError" in text else "code",
            ["原脚本异常退出，请查看 run.log"],
            len(rows),
        )
    if "暂无论文" in text and not files:
        return code, "empty", ["原脚本报告该时段暂未发布。"], 0
    if len(files) != 1 or "出错" in text or "获取论文失败" in text:
        issues.append("原脚本没有正常产出，或存在未处理的条目")
    if issues:
        return code, "quality", issues, len(rows)
    if not rows:
        return code, "empty", ["本次没有匹配作者的论文"], 0
    return code, "legacy", [], len(rows)
