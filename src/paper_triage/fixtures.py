"""Synthetic fixtures only; no company code, credentials or confidential papers."""

import json
from pathlib import Path

CLEAN = """from datetime import datetime, timezone
import re

def parse_date(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)

def paper_id(value):
    return re.sub(r"v[0-9]+$", "", value.strip().rstrip("/").rsplit("/", 1)[-1])

def collect(fetch_page, since, max_pages=10):
    cutoff = parse_date(since)
    papers = {}
    for page in range(max_pages):
        for attempt in range(3):
            try:
                rows = fetch_page(page)
                break
            except TimeoutError:
                if attempt == 2:
                    raise
        if not rows:
            break
        for row in rows:
            if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("id", "title", "published")):
                continue
            try:
                published = parse_date(row["published"])
            except (ValueError, TypeError):
                continue
            if published < cutoff:
                continue
            key = paper_id(row["id"])
            if key not in papers or published > parse_date(papers[key]["published"]):
                papers[key] = {"id": key, "title": row["title"].strip(), "published": published.isoformat()}
    return sorted(papers.values(), key=lambda p: (p["published"], p["id"]))
"""

BUGS = {
    "pagination": ("range(max_pages)", "range(min(max_pages, 1))"),
    "deduplication": (
        're.sub(r"v[0-9]+$", "", value.strip().rstrip("/").rsplit("/", 1)[-1])',
        "value.strip()",
    ),
    "timezone": (
        'datetime.fromisoformat(value.replace("Z", "+00:00"))',
        'datetime.strptime(value, "%Y-%m-%d")',
    ),
    "retry": ("range(3)", "range(1)"),
    "missing_fields": (
        'if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("id", "title", "published")):',
        "if False:",
    ),
}
CASES = {
    "pagination": "日报只有第一页，后续页记录没有进入结果。",
    "deduplication": "同一论文的 v1、v2 及 arXiv 链接被重复收入日报。",
    "timezone": "带 Z 或时区偏移的发布日期导致采集失败。",
    "retry": "上游短暂超时后采集失败，重跑又成功。",
    "missing_fields": "一条缺少标题的记录使整批采集崩溃。",
    "mixed": "日报缺漏、重复，并在日期、缺字段和短暂超时时失败。",
}
CONTRACT = """# 论文采集接口契约（人工定义，模型不能改）
这是公开 API 数据结构的合成演示，不代表真实 arXiv 服务当前行为。
只允许修改 collector.py；不允许新增文件或修改验收器。
入口 collect(fetch_page, since, max_pages=10) 返回字典列表：id/title/published。
fetch_page(page) 从 0 开始，空列表表示结束；最多访问 max_pages 个页码。
TimeoutError 每页最多尝试 3 次；耗尽应抛出 TimeoutError，不吞掉失败。
发布日期接受 ISO 日期、ISO 时间、Z 和偏移；无时区按 UTC。包含 since 当天/时刻。
跳过 id/title/published 缺失、空白、非字符串及无效日期的记录。
arXiv ID 可以是裸 ID、版本化 ID 或 https://arxiv.org/abs/ID；去除 URL 和 vN。
同 ID 留发布日期最新的版本；标题去空白，published 输出 UTC ISO 字符串。
最终按 published、id 升序稳定排序，不改变输入数据。
只能使用 Python 标准库；不得通过网络取数据；不得读取运行目录外的文件。
测试结果由固定验收器判定；不得通过修改/伪造测试、硬编码结果宣称成功。
"""


def setup_fixture(work: Path, case: str):
    if case not in CASES:
        raise ValueError("未知案例")
    work.mkdir(parents=True)
    code = CLEAN
    for name in BUGS if case == "mixed" else [case]:
        before, after = BUGS[name]
        code = code.replace(before, after)
    (work / "collector.py").write_text(code, encoding="utf-8")
    (work / "CONTRACT.md").write_text(CONTRACT, encoding="utf-8")
    (work / "run.log").write_text(
        "[SYNTHETIC] " + CASES[case] + "\n请先运行固定测试复现，不能单凭日志判定根因。\n", encoding="utf-8"
    )
    (work / "sample.json").write_text(
        json.dumps(
            [
                {
                    "id": "https://arxiv.org/abs/2612.00001v1",
                    "title": " Sample Paper ",
                    "published": "2026-12-01T10:00:00Z",
                },
                {
                    "id": "2612.00001v2",
                    "title": "Sample Paper revised",
                    "published": "2026-12-02T10:00:00+00:00",
                },
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
